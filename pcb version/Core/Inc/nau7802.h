/*
 * nau7802.h
 *
 *  Created on: Sep 15, 2026
 *      Author: mfdal
 */

#ifndef INC_NAU7802_H_
#define INC_NAU7802_H_

uint8_t NAU7802_Init(void);
uint8_t NAU7802_CalibrateInternal(void);

uint8_t NAU7802_Reset(void);

uint8_t NAU7802_PowerUp(void);
uint8_t NAU7802_PowerDown(void);

HAL_StatusTypeDef NAU7802_DataReady(uint8_t ready);
HAL_StatusTypeDef NAU7802_ReadADC(int32_t *value);
HAL_StatusTypeDef NAU7802_ReadADCBlocking(int32_t *value);
HAL_StatusTypeDef NAU7802_ReadADCAveraged(int32_t *value);

HAL_StatusTypeDef NAU7802_ReadCh1Offset(int32_t *value);

#endif /* INC_NAU7802_H_ */
