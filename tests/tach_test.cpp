#include "../firmware/SpindleSense/tach_filter.h"
#include <cassert>
#include <cstdio>

int main() {
  TapePulse strip;
  assert(!strip.change(1000,true));
  assert(!strip.change(1030,false));
  assert(!strip.change(10000,true));
  assert(strip.change(12000,false)==10000);
  assert(!strip.change(12050,true));
  assert(!strip.change(12400,false));
  assert(!strip.change(50000,true));
  assert(strip.change(54000,false)==50000);
  TachFilter t;
  for (int i=1;i<=200;i++) t.update(i*10000,i*10000,false,false);
  assert(t.fault && !t.count && !t.rpm);
  t.update(3000000,0,false,false);
  assert(!t.fault);
  t.update(3010000,3010000,false,true);
  t.update(3050000,3050000,false,true);
  assert(!t.count && !t.rpm);
  t.update(3090000,3090000,false,true);
  assert(t.count==1 && t.rpm==1500);
  t.update(3140000,3140000,false,false);
  assert(t.count==1 && t.rpm>0 && t.coasting);
  t.update(4140000,0,false,false);
  assert(!t.rpm && !t.fault && !t.coasting);
  t.update(4150000,4150000,false,true);
  t.update(4151000,4151000,false,true);
  assert(t.fault && !t.count);
  TachFilter lost;
  for(int i=1;i<=5;i++) lost.update(i*20000,i*20000,false,true);
  assert(lost.rpm==3000 && lost.count==3);
  lost.update(1100000,0,false,true);
  assert(lost.fault && lost.rpm==0 && lost.count==3);
  TachFilter fast;
  fast.update(10000,10000,false,true);
  fast.update(19999,19999,false,true);
  assert(fast.fault && !fast.count);
  TachFilter missed;
  missed.update(40000,40000,true,true);
  assert(missed.fault && !missed.count);
  puts("Tach filter checks passed");
}
