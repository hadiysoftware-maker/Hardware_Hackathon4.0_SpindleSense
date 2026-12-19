#pragma once

// Rev 5.0 PCB ("CNC FAULT DETECTOR") Authoritative GPIO Mapping
// Target board: PCB Cupid Glyph ESP32-S3 (GD004)

#define PIN_MPU_SDA      4
#define PIN_MPU_SCL      5

#define PIN_CURRENT      10   // ADC1_CH9 via voltage divider
#define PIN_IR           2    // IR reflective tachometer (falling edge)

#define PIN_AIN1         9    // TB6612FNG AIN1
#define PIN_AIN2         8    // TB6612FNG AIN2
#define PIN_PWMA         7    // TB6612FNG PWMA
// Note: TB6612FNG STBY is hardware pulled-up to 3.3V via R4 (no GPIO).

#define PIN_I2S_SCK      13   // ICS-43434 BCLK
#define PIN_I2S_SD       14   // ICS-43434 DOUT
#define PIN_I2S_WS       15   // ICS-43434 LRCLK

#define PIN_LED_R        17   // Common-anode RGB Red (active LOW)
#define PIN_LED_G        16   // Common-anode RGB Green (active LOW)
#define PIN_LED_B        18   // Common-anode RGB Blue (active LOW)

#define PIN_BUZZER       6    // Active-HIGH via transistor/MOSFET Q1
