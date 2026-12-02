"""
Receive LoRa packets from the beehive monitor and bridge to PostgREST on a Pi.
"""

# Imports
import supervisor
import time
import traceback

import json
from os import getenv
import struct
import time

import board
import busio
from digitalio import DigitalInOut
import rtc
import adafruit_datetime as datetime

from adafruit_esp32spi import adafruit_esp32spi
import adafruit_connection_manager
import adafruit_requests
import adafruit_ntp

import adafruit_datetime as datetime

import adafruit_logging as logging

from adafruit_rfm9x import RFM9x

from helpers import StatusLED

# === USER INPUT ===

GATEWAY_ID = 1 # your gateway id
HEARTBEAT_INTERVAL = 60 # seconds

LORA_FREQ = 915.0  # MHz
GATEWAY_ADDR = "http://192.168.4.110:3001"
READINGS_URL = GATEWAY_ADDR + "/readings"
HEARTBEAT_URL = GATEWAY_ADDR + "/gateway_heartbeat"
COMMANDS_URL = GATEWAY_ADDR + "/commands_queue"

# packet format
rx_packet_format = "<BBHIBHiiiiiiiiiihHhHHHH"
tx_packet_format = "<HHB"
time_packet_format = "<HHBI"
interval_packet_format = "<HHBH"

FLAG_TIME_REQUEST = 0x1
FLAG_INT_HDC3022_ERROR = 0x2
FLAG_EXT_HDC3022_ERROR = 0x4
FLAG_BMP585_ERROR = 0x8
FLAG_NAU7802_ERROR = 0x10
FLAG_TEST_PACKET = 0x20

REPLY_FLAG_TIME_PACKET = 0x40
REPLY_FLAG_INTERVAL = 0x80

PACKET_VERSION = 4

PACKET_QUEUE_SIZE = 100

# === END USER INPUT ===

logger = logging.getLogger("inside unit")
logger.setLevel(logging.DEBUG)

logger.info(f"Gateway (id {GATEWAY_ID}) awake")

# status leds
# fmt: off
power_led   = StatusLED(board.A3)
wifi_led    = StatusLED(board.A0)
lora_led    = StatusLED(board.A1)
wifi_tx_led = StatusLED(board.A2)
# fmt: on

# blinkenlights!
power_led.on()
time.sleep(0.15)
wifi_led.on()
time.sleep(0.15)
lora_led.on()
time.sleep(0.15)
wifi_tx_led.on()
time.sleep(1)

power_led.off()
time.sleep(0.15)
wifi_led.off()
time.sleep(0.15)
lora_led.off()
time.sleep(0.15)
wifi_tx_led.off()
time.sleep(1.5)

power_led.on()

# LoRa Setup


def crc16_ccitt(data):
    crc = 0xFFFF

    for byte in data:
        crc ^= byte << 8

        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc <<= 1

            crc &= 0xFFFF

    return crc

def main():
    rfm_cs = DigitalInOut(board.D25)
    rfm_reset = DigitalInOut(board.D24)

    lora = RFM9x(board.SPI(), rfm_cs, rfm_reset, LORA_FREQ)
    lora.tx_power = 23
    lora.spreading_factor = 7

    lora.receive_timeout = 10

    # WiFi setup

    ssid = getenv("CIRCUITPY_WIFI_SSID")
    password = getenv("CIRCUITPY_WIFI_PASSWORD")

    # Featherwing Wiring
    esp32_cs = DigitalInOut(board.D13)
    esp32_ready = DigitalInOut(board.D11)
    esp32_reset = DigitalInOut(board.D12)

    spi = board.SPI()

    esp = adafruit_esp32spi.ESP_SPIcontrol(spi, esp32_cs, esp32_ready, esp32_reset)

    pool = adafruit_connection_manager.get_radio_socketpool(esp)
    ssl_context = adafruit_connection_manager.get_radio_ssl_context(esp)
    requests = adafruit_requests.Session(pool, ssl_context)

    if esp.status == adafruit_esp32spi.WL_IDLE_STATUS:
        logger.debug("ESP32 found and in idle mode")
    else:
        logger.critical("could not find ESP32")
        wifi_led.on()
        while True:
            power_led.on()
            time.sleep(1)
            power_led.off()
            time.sleep(1)

    logger.info("Connecting to WiFi...")
    wifi_led.blink(1)
    for wifi_retries in range(3):
            try:
                esp.connect_AP(ssid, password)
                if esp.is_connected:
                    break
            except OSError as e:
                logger.error(f"could not connect to WiFi, retrying: {e}")
                continue
            
    if not esp.is_connected:
        logger.critical("could not connect to WiFi")
        wifi_led.on()
        while True:
            power_led.on()
            time.sleep(1)
            power_led.off()
            time.sleep(1)
            
    logger.info(f"Connected to {esp.ap_info.ssid}")
    logger.debug(f"RSSI: {esp.ap_info.rssi}, my IP address is {esp.ipv4_address}")

    ntp = adafruit_ntp.NTP(pool, tz_offset=0, cache_seconds=3600)

    ntp_success = False
    wifi_led.blink(1)
    for ntp_retries in range(3):
        try:
            rtc.RTC().datetime = ntp.datetime
            logger.debug("set RTC to NTP")
            ntp_success = True
            break
        except Exception as e:
            logger.error(f"NTP sync failed with {e}, retrying (#{ntp_retries})")

    if not ntp_success:
        wifi_led.on()
        while True:
            power_led.on()
            time.sleep(1)
            power_led.off()
            time.sleep(1)

    jwt = getenv("JWT_SECRET")
    header = {
        "Authorization": f"Bearer {jwt}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }

    wifi_led.on()

    # end WiFi setup

    logger.info("Mainloop start")

    data_to_upload = []
    command_to_send = {}
    command_sent = False

    last_heartbeat = 0

    while True:
        lora_led.on()
        raw_packet = lora.receive(with_header=True, timeout=0.2)
        lora_led.off()
        if raw_packet is None:
            raw_packet = lora.receive(with_header=True)
        if (raw_packet is not None) and (len(data_to_upload) < PACKET_QUEUE_SIZE):
            logger.info(f"Got a packet ({len(data_to_upload)} in queue [{PACKET_QUEUE_SIZE} max])")
            # we got a packet and have space for it
            try:
                packet = struct.unpack(rx_packet_format, raw_packet)
            except RuntimeError:
                continue
            (
                packet_version,
                node_id,
                sequence,
                timestamp,
                flags,
                backlog,
                weight, w2, w3, w4, w5, w6, w7, w8, w9, w10,
                temperature,
                humidity,
                ext_temp,
                ext_humid,
                baro_pressure,
                rain_tips,
                crc,
            ) = packet
            
            if packet_version != PACKET_VERSION:
                logger.critical("Packet version mismatch! Dropping packet.")
                continue
            
            calculated_crc = crc16_ccitt(raw_packet[:-2])
            
            temperature /= 100
            humidity /= 100
            baro_pressure /= 10

            # fmt: off
            int_hdc3022_error = bool(flags & FLAG_INT_HDC3022_ERROR)
            ext_hdc3022_error = bool(flags & FLAG_EXT_HDC3022_ERROR)
            bmp585_error      = bool(flags & FLAG_BMP585_ERROR)
            nau7802_error     = bool(flags & FLAG_NAU7802_ERROR)
            test_packet       = bool(flags & FLAG_TEST_PACKET)
            # fmt: on

            logger.debug(
                f"timestamp {timestamp}\nweight {weight}\nflags: {flags}\nbacklog: {backlog} packets"
            )
            logger.debug(f"crc: {crc}, calc crc: {calculated_crc}")
            logger.debug(f"SNR: {lora.snr}, RSSI: {lora.rssi}")

            if calculated_crc == crc:
                logger.debug("Good CRC, sending ACK")
                ack_flags = 0
                if flags & FLAG_TIME_REQUEST:
                    logger.info("sending time update")
                    ack_flags = REPLY_FLAG_TIME_PACKET
                    ack = struct.pack(
                        time_packet_format, sequence, calculated_crc, ack_flags, int(time.time())
                    )
                elif command_to_send and not(command_sent) and (node_id == command_to_send['node_id']):
                    logger.info(f"sending command {command_to_send}")
                    if (command_to_send['command'] == 'interval') and (command_to_send['value'] >= 5):
                        ack_flags = REPLY_FLAG_INTERVAL
                        ack = struct.pack(interval_packet_format, sequence, calculated_crc, ack_flags, command_to_send['value'])
                        command_sent = True
                    else:
                        ack = struct.pack(tx_packet_format, sequence, calculated_crc, ack_flags)
                else:
                    ack = struct.pack(tx_packet_format, sequence, calculated_crc, ack_flags)
                lora_led.on()
                lora.send(ack)
                lora_led.off()
                timestamp_isoformat = (
                    datetime.datetime.fromtimestamp(timestamp).isoformat() + "+00"
                )
                now_isoformat = datetime.datetime.now().isoformat() + "+00"

                if timestamp < 1767225600:
                    suspect_packet = True  # rtc wasn't set
                elif packet_version != PACKET_VERSION:
                    suspect_packet = True
                else:
                    suspect_packet = False

                data = {
                    "node_id": node_id,
                    "ts": timestamp_isoformat,
                    "ts_rxd": now_isoformat,
                    "backlog": backlog,
                    "raw_weight": weight,
                    "w2": w2,
                    "w3": w3,
                    "w4": w4,
                    "w5": w5,
                    "w6": w6,
                    "w7": w7,
                    "w8": w8,
                    "w9": w9,
                    "w10": w10,
                    "hive_temp_c": temperature,
                    "hive_humid_pct": humidity,
                    "external_temp_c": ext_temp,
                    "external_humid_pct": ext_humid,
                    "baro_pressure_hpa": baro_pressure,
                    "rain_tips": rain_tips,
                    "suspect_packet": suspect_packet,
                    "lora_rssi_dbm": lora.rssi,
                    "lora_snr_db": lora.snr,
                    "int_hdc3022_error": int_hdc3022_error,
                    "ext_hdc3022_error": ext_hdc3022_error,
                    "bmp585_error": bmp585_error,
                    "nau7802_error": nau7802_error,
                    "test_packet": test_packet,
                }

                logger.debug("adding to queue")
                data_to_upload.append(data)
            else:
                logger.error("CRC fail :(")
        else:
            if command_sent:
                res = requests.patch(COMMANDS_URL + f"?command_id=eq.{command_id}", json={"sent": True}, headers=header)
                command_sent = False
                
            if data_to_upload:
                logger.info("Posting to Pi")
                wifi_tx_led.on()
                try:
                    for data in data_to_upload:
                        res = requests.post(READINGS_URL, json=data, headers=header)
                        logger.debug(f"Posted, got <{res.text}>")
                    wifi_tx_led.off()
                    data_to_upload = []
                except Exception as e:
                    logger.error(f"Failed to POST with {e}")
                    
            if (time.time() - last_heartbeat) >= HEARTBEAT_INTERVAL:
                last_heartbeat = time.time()
                logger.debug("Sending heartbeat")
                try:
                    res = requests.post(HEARTBEAT_URL, json={"gateway_id":GATEWAY_ID}, headers=header)
                    logger.debug(f"Posted heartbeat, got <{res.text}>")
                except Exception as e:
                    logger.error(f"Failed to POST with {e}")
        
            res = requests.get(COMMANDS_URL + "?sent=eq.false")        
            commands = res.json()

            if commands:
                command_id = commands[0]["command_id"]
                command_to_send = commands[0]
                logger.info(f"queuing {command_to_send}")
                res = requests.patch(COMMANDS_URL + f"?command_id=eq.{command_id}", json={"queued": True}, headers=header)


try:
    main()

except Exception as e:
    with open("/crash.log", "a") as f:
        f.write("\n--- CRASH ---\n")
        f.write(str(e) + "\n")
        traceback.print_exception(e, file=f)

    time.sleep(2)
    supervisor.reload()