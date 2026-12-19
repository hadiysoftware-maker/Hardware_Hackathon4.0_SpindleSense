#include <Arduino.h>
#include <ESP_I2S.h>
#include "config.h"
#include "pins.h"
#include "microphone.h"

#include <driver/gpio.h>
static I2SClass mic;
static int bands[8]={};
static constexpr float PI_F=3.14159265358979323846f;
static void computeFft(float *re, float *im, int n) {
  int j = 0;
  for (int i = 1; i < n; ++i) {
    int bit = n >> 1;
    while (j & bit) {
      j ^= bit;
      bit >>= 1;
    }
    j ^= bit;
    if (i < j) {
      float tr = re[i]; re[i] = re[j]; re[j] = tr;
      float ti = im[i]; im[i] = im[j]; im[j] = ti;
    }
  }
  for (int len = 2; len <= n; len <<= 1) {
    float ang = -2.0f * PI_F / (float)len;
    float wlenRe = cosf(ang);
    float wlenIm = sinf(ang);
    for (int i = 0; i < n; i += len) {
      float wRe = 1.0f;
      float wIm = 0.0f;
      for (int k = 0; k < len / 2; ++k) {
        int u = i + k;
        int v = u + len / 2;
        float tRe = re[v] * wRe - im[v] * wIm;
        float tIm = re[v] * wIm + im[v] * wRe;
        re[v] = re[u] - tRe;
        im[v] = im[u] - tIm;
        re[u] += tRe;
        im[u] += tIm;
        float nextRe = wRe * wlenRe - wIm * wlenIm;
        wIm = wRe * wlenIm + wIm * wlenRe;
        wRe = nextRe;
      }
    }
  }
}

// 512 samples at 32 kHz. Integrate single-sided Hann-windowed power
// over octave bands from 62.5 Hz through 16 kHz. No raw audio leaves the ESP.
static void measureBands(const int32_t *samples,int slot,int *out){
  static float re[512],im[512],window[512];
  static bool initialized=false;
  float avg=0;
  for(int i=0;i<512;i++){
    re[i]=(samples[i*2+slot]>>8)/8388608.0f;
    avg+=re[i]/512;
    if(!initialized)window[i]=0.5f-0.5f*cosf(2*PI_F*i/512);
  }
  initialized=true;
  for(int i=0;i<512;i++){re[i]=(re[i]-avg)*window[i];im[i]=0;}
  computeFft(re,im,512);
  for(int b=0;b<8;b++){
    float power=0;
    for(int i=1<<b;i<(2<<b);i++)power+=re[i]*re[i]+im[i]*im[i];
    out[b]=lroundf(10*log10f(fmaxf(1e-12f,power*2/(512*512*0.375f))));
  }
}

static portMUX_TYPE micMux=portMUX_INITIALIZER_UNLOCKED;
static float level=NAN;
static uint32_t stamp=0;
static const char* diagnostic="Disabled";
static void publishMic(const char* message,float db=NAN,const int* values=nullptr){
  portENTER_CRITICAL(&micMux);
  diagnostic=message;
  if(values)memcpy(bands,values,sizeof(bands));
  level=db;
  stamp=millis();
  portEXIT_CRITICAL(&micMux);
}
float microphoneLevel(const char*& message,int* out){
  portENTER_CRITICAL(&micMux);
  message=diagnostic;
  memcpy(out,bands,sizeof(bands));
  float db=level;
  if(isfinite(db)&&millis()-stamp>500){db=NAN;message="I2S stalled";}
  portEXIT_CRITICAL(&micMux);
  return db;
}

// Read both slots. Only a level and channel status leave this task.
static void listenMic(void*) {
  static int32_t frames[512*2];
  for(;;){
    mic.setPins(PIN_I2S_SCK,PIN_I2S_WS,-1,PIN_I2S_SD);
    if(!mic.begin(I2S_MODE_STD,32000,I2S_DATA_BIT_WIDTH_32BIT,I2S_SLOT_MODE_STEREO,I2S_STD_SLOT_BOTH)){
      publishMic("I2S init failed");
      mic.end();
      vTaskDelay(pdMS_TO_TICKS(3000));
      continue;
    }
    gpio_set_pull_mode((gpio_num_t)PIN_I2S_SD,GPIO_PULLDOWN_ONLY);
    unsigned errors=0,empty=0;
    static const char* zeroReason="GPIO14 all zero";
    while(errors<5){
      size_t count=mic.readBytes((char*)frames,sizeof(frames));
      if(count!=sizeof(frames)){
        publishMic("I2S read failed");
        errors++;
        vTaskDelay(pdMS_TO_TICKS(50));
        continue;
      }
      errors=0;
      const int n=count/8;
      double energy=0;
      int slot=0;
      bool zeros=true;
      for(int ch=0;ch<2;++ch){
        double sum=0,squares=0;
        for(int i=ch;i<n*2;i+=2){
          int32_t sample=frames[i]>>8;
          if(sample)zeros=false;
          double x=sample/8388608.0;
          sum+=x;squares+=x*x;
        }
        double variance=(squares-sum*sum/n)/n;
        if(variance>energy){energy=variance;slot=ch;}
      }
      if(energy>1e-12 && energy<1){
        empty=0;
        int out[8];
        measureBands(frames,slot,out);
        publishMic(slot?"I2S right":"I2S left",10*log10(energy),out);
      }else{
        publishMic(zeros?zeroReason:"I2S flat data");
        // Avoid repeatedly tearing down the peripheral while a disconnected
        // microphone returns zeros. Continue reading for recovery throughout.
        if(++empty>=240 && !strcmp(zeroReason,"GPIO14 all zero")){
          // Input only. Never drive SD. Discard the probe and all buffered
          // samples by restarting RX before resuming measurements.
          if(zeros){
            gpio_set_pull_mode((gpio_num_t)PIN_I2S_SD,GPIO_PULLUP_ONLY);
            vTaskDelay(pdMS_TO_TICKS(5));
            int high=0;
            for(int k=0;k<256;k++){
              high+=gpio_get_level((gpio_num_t)PIN_I2S_SD);
              delayMicroseconds(7);
            }
            gpio_set_pull_mode((gpio_num_t)PIN_I2S_SD,GPIO_PULLDOWN_ONLY);
            zeroReason=high==0?"SD stays low":high==256?"SD undriven":"SD changes / zero audio";
            publishMic(zeroReason);
          }
          break;
        }
      }
      vTaskDelay(1);
    }
    mic.end();
    vTaskDelay(pdMS_TO_TICKS(500));
  }
}
void microphoneInit(){
#if ENABLE_MIC
  pinMode(PIN_I2S_SD,INPUT_PULLDOWN);
  mic.setTimeout(200);
  publishMic("I2S starting");
  if(xTaskCreatePinnedToCore(listenMic,"mic",6144,nullptr,1,nullptr,0)!=pdPASS)
    publishMic("I2S task failed");
#endif
}
