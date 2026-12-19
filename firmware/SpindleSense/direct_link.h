#pragma once
#include <mbedtls/md.h>
#include <lwip/sockets.h>
#include "link_key.h"

// Only commTask owns the socket. Motor control never waits on network I/O.
static WiFiServer listener(8766);
static WiFiClient peer;
static bool listening=false, hasPeer=false;
static volatile bool linkUp=false;
static uint8_t challenge[33], sessionKey[32], rx[320];
static size_t used=0;
static uint32_t connectedAt=0, txSeq=0, rxSeq=0, lastRx=0;
struct Ack { char text[192]; };
static QueueHandle_t ackQueue;
static void handleIncomingJsonCmd(const char*,size_t);

static bool mac256(const uint8_t *key,const uint8_t *data,size_t n,uint8_t *out) {
  return mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),key,32,data,n,out)==0;
}
static bool verifyMac(const uint8_t* key,const uint8_t* data,size_t n,const uint8_t* tag) {
  uint8_t digest[32];
  if(!mac256(key,data,n,digest))return false;
  volatile uint8_t diff=0;
  for(int i=0;i<32;i++) diff=diff|(digest[i]^tag[i]);
  return diff==0;
}
// A partially written signed frame must finish before the next sequence number.
static uint8_t frame[11+768+32];
static size_t pending=0, offset=0;
static uint32_t queuedAt=0, stalls=0;
static const char *lastClose="boot";
static bool recoverWifi=false;
static uint32_t lostAt=0;
static void closePeer(const char *reason="protocol"){
  if(linkUp){
    lastClose=reason;
    recoverWifi=strcmp(reason,"wifi lost") && strcmp(reason,"ip changed");
    lostAt=millis();
  }
  pending=offset=0;
  linkUp=false;
  if(hasPeer)peer.stop();
  hasPeer=false; used=0;
  xQueueReset(qCmd);
  xQueueReset(ackQueue);
}
// One nonblocking attempt per pass. Continue servicing RX, especially Stop,
// even when the hotspot temporarily cannot accept any more bytes.
static void flushFrame(){
  if(!pending)return;
  // Keep the active-drive deadline. Only a disarmed stationary drive can
  // wait for a hotspot retransmission within the host's idle stream deadline.
  const uint32_t limit=linkUp && driveIdle ? 5500 : 1200;
  if(millis()-queuedAt>=limit){closePeer("send timeout");return;}
  int count=send(peer.fd(),frame+offset,pending-offset,MSG_DONTWAIT);
  if(count>0){
    offset+=count;
    if(offset==pending)pending=offset=0;
    return;
  }
  if(count<0 && (errno==EAGAIN||errno==EWOULDBLOCK||errno==EINTR||errno==ENOMEM||errno==ENOBUFS)){
    stalls++;
    return;
  }
  closePeer("send error");
}
static void startFrame(size_t size){
  queuedAt=millis();
  pending=size;
  offset=0;
  flushFrame();
}
static bool transmit(uint8_t type,const void* payload,uint16_t size){
  if(!linkUp||pending||size>768)return false;
  uint32_t seq=++txSeq,tick=millis();
  frame[0]=type;
  memcpy(frame+1,&size,2); memcpy(frame+3,&seq,4); memcpy(frame+7,&tick,4);
  memcpy(frame+11,payload,size);
  if(!mac256(sessionKey,frame,11+size,frame+11+size)){closePeer();return false;}
  startFrame(43+size);
  return linkUp;
}
static void serviceLink(){
  if(WiFi.status()!=WL_CONNECTED){
    if(hasPeer)closePeer("wifi lost");
    recoverWifi=false;
    if(listening){listener.end();listening=false;}
    return;
  }
  // One reassociation after a lost authenticated session. A hotspot can
  // retain a lease long after traffic has stopped. Never cycle a live peer.
  if(recoverWifi && !hasPeer && driveIdle && millis()-lostAt>=20000){
    recoverWifi=false;
    if(listening){listener.end();listening=false;}
    lastWifiAttemptMs=millis();
    WiFi.reconnect();
    return;
  }
  static IPAddress bound;
  if(listening && bound!=WiFi.localIP()){closePeer("ip changed");listener.end();listening=false;}
  if(!listening){
    static uint32_t failedAt=0;
    if(failedAt && millis()-failedAt<500)return;
    bound=WiFi.localIP();
    listener.begin();
    if(!listener){listener.end();failedAt=millis();return;}
    listener.setNoDelay(true);
    listening=true;
  }
  if(!hasPeer){
    peer=listener.accept();
    if(!peer)return;
    hasPeer=true;peer.setNoDelay(true);connectedAt=millis();
    esp_fill_random(challenge+1,16);
    memcpy(frame,challenge+1,16);
    startFrame(16);
  }else{
    flushFrame();
  }
  if(!hasPeer||(!linkUp&&pending))return;
  if((!linkUp && millis()-connectedAt>2500)||
     (linkUp && millis()-lastRx>(driveIdle?15000U:8000U))){closePeer("receive timeout");return;}
  for(int i=0;i<8;i++){
    size_t need=linkUp?11:48;
    if(linkUp && used>=11){
      uint16_t n;memcpy(&n,rx+1,2);
      if(rx[0]!=PKT_TYPE_CMD||n==0||n>=256){closePeer();return;}
      need=43+n;
    }
    if(used<need){
      int got=recv(peer.fd(),rx+used,need-used,MSG_DONTWAIT);
      if(got<0 && (errno==EAGAIN||errno==EWOULDBLOCK||errno==EINTR))return;
      if(got<=0){closePeer(got==0?"peer closed":"receive error");return;}
      used+=got;
      if(used<need || need==11)continue;
    }
    if(!linkUp){
      memcpy(challenge+17,rx,16);
      challenge[0]='S';
      if(!verifyMac(LINK_KEY,challenge,33,rx+16)){closePeer();return;}
      challenge[0]='K';
      if(!mac256(LINK_KEY,challenge,33,sessionKey)){closePeer();return;}
      txSeq=rxSeq=0;lastStatusMs=millis()-1000;
      xQueueReset(qVib);xQueueReset(qFeat);
      recoverWifi=false;
      linkUp=true;
    }else{
      uint32_t seq,tick;
      memcpy(&seq,rx+3,4);memcpy(&tick,rx+7,4);
      if(!verifyMac(sessionKey,rx,need-32,rx+need-32)||seq!=++rxSeq){
        closePeer();return;
      }
      // Never execute delayed commands. A late idle ping must not tear down TCP.
      if(millis()-tick>1000){
        char cmd[24]={};
        rx[need-32]=0;
        if(!extractJsonString((const char*)rx+11,"cmd",cmd,sizeof(cmd)) ||
           (strcmp(cmd,"ping")!=0 && !(driveIdle && !strcmp(cmd,"set_state")))){
          closePeer("late command");return;
        }
        used=0;
        continue;
      }
      handleIncomingJsonCmd((const char*)rx+11,need-43);
    }
    used=0;lastRx=millis();
  }
}
