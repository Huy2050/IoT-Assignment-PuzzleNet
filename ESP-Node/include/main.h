#ifndef INCLUDE_MAIN_H
#define INCLUDE_MAIN_H

#include <stdio.h>
#include "global.h"
#include "button.h"
#include "led.h"
#include "lcd_display.h"
#include "espnow_comm.h"
#include "node_a_fsm.h"

#ifdef NODE_A_MOCK_MODE
#include "mock_node_b_serial.h"
#endif

#endif // INCLUDE_MAIN_H
