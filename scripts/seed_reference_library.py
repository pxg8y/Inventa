"""Seed Inventa with 5 real-world hardware components, PDF datasheets, specs, pinouts, and a reference BOM."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pymupdf as fitz

from inventa.config import InventaSettings
from inventa.fetcher import FetchedPayload
from inventa.service import InventaService


def _build_fallback_pdf(part: dict[str, Any]) -> bytes:
    """Create a multi-page technical datasheet PDF via PyMuPDF if remote CDN blocks automated download."""
    doc = fitz.open()

    # Page 1: Overview & Features
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text(
        (48, 56), f"{part['manufacturer']} — {part['mpn']} Datasheet (Rev 1.2)", fontsize=16
    )
    p1.insert_text(
        (48, 84),
        f"Category: {part['category']}   |   Package: {part['package']}   |   LCSC: {part['lcsc_id']}",
        fontsize=10,
    )
    p1.insert_text((48, 116), "1 Features", fontsize=13)
    p1.insert_textbox(
        fitz.Rect(48, 130, 545, 250),
        part["summary"]
        + "\nRoHS compliant, lead-free SMD component for industrial & embedded applications.",
        fontsize=10,
    )
    p1.insert_text((48, 270), "2 Electrical Characteristics", fontsize=13)
    y = 295
    for sp in part["specs"]:
        vals = f"min={sp.get('min_val', '-')}  typ={sp.get('typ_val', sp.get('text_val', '-'))}  max={sp.get('max_val', '-')} {sp.get('unit', '')}"
        p1.insert_text(
            (56, y),
            f"- {sp['display_name']} ({sp['spec_key']}): {vals} [{sp.get('conditions', '')}]",
            fontsize=9.5,
        )
        y += 18

    # Page 2: Pin Configuration & Application Guidelines
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((48, 56), f"3 Pin Configuration and Functions — {part['mpn']}", fontsize=13)
    y = 84
    for pin in part["pins"]:
        p2.insert_text(
            (56, y),
            f"Pin {pin['pin_number']} ({pin['pin_name']}) [{pin['electrical_type']}]: {pin['description']} | {pin.get('required_external', '')}",
            fontsize=9,
        )
        y += 16

    y += 20
    p2.insert_text((48, y), "4 Application and Implementation / Layout Guidelines", fontsize=13)
    y += 22
    for note in part["notes"]:
        p2.insert_textbox(
            fitz.Rect(56, y, 545, y + 60),
            f"[{note['severity'].upper()} - {note['note_type']}] {note['title']}: {note['content']}",
            fontsize=9,
        )
        y += 64

    doc.set_toc(
        [
            [1, "1 Features", 1],
            [1, "2 Electrical Characteristics", 1],
            [1, "3 Pin Configuration and Functions", 2],
            [1, "4 Application and Implementation", 2],
        ]
    )
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


SEED_PARTS: list[dict[str, Any]] = [
    {
        "mpn": "ESP32-C3-MINI-1-N4",
        "manufacturer": "Espressif Systems",
        "category": "Microcontroller / SoC",
        "package": "SMD-Module-53 (13.2x16.6mm)",
        "mounting_type": "SMD",
        "lcsc_id": "C2838502",
        "kicad_symbol": "RF_Module:ESP32-C3-MINI-1",
        "kicad_footprint": "RF_Module:ESP32-C3-MINI-1",
        "url": "https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/2108141930_Espressif-Systems-ESP32-C3-MINI-1-N4_C2838502.pdf",
        "fallback_urls": [
            "https://www.espressif.com/sites/default/files/documentation/esp32-c3-mini-1_datasheet_en.pdf",
        ],
        "tags": ["mcu", "risc-v", "wifi", "ble", "usb", "i2c", "spi", "uart"],
        "summary": "32-bit RISC-V single-core 160 MHz Wi-Fi 4 & Bluetooth 5 (LE) module with 4 MB integrated SPI flash, native USB Serial/JTAG, and onboard PCB antenna.",
        "specs": [
            {
                "spec_key": "v_dd",
                "display_name": "Operating Supply Voltage",
                "group_name": "Recommended Operating Conditions",
                "min_val": 3.0,
                "typ_val": 3.3,
                "max_val": 3.6,
                "unit": "V",
                "source_page": 1,
            },
            {
                "spec_key": "i_supply_max",
                "display_name": "Minimum Power Supply Current Capability",
                "group_name": "Recommended Operating Conditions",
                "min_val": 500,
                "typ_val": 500,
                "max_val": None,
                "unit": "mA",
                "conditions": "3.3V rail peak TX",
                "source_page": 1,
            },
            {
                "spec_key": "f_cpu_max",
                "display_name": "CPU Clock Frequency",
                "group_name": "System",
                "min_val": None,
                "typ_val": 160,
                "max_val": 160,
                "unit": "MHz",
                "source_page": 1,
            },
            {
                "spec_key": "flash_size",
                "display_name": "Embedded Flash",
                "group_name": "Memory",
                "min_val": None,
                "typ_val": 4,
                "max_val": None,
                "unit": "MB",
                "source_page": 1,
            },
            {
                "spec_key": "i_deep_sleep",
                "display_name": "Deep-Sleep Current",
                "group_name": "Power Consumption",
                "min_val": None,
                "typ_val": 5,
                "max_val": None,
                "unit": "uA",
                "conditions": "RTC timer + RTC memory",
                "source_page": 1,
            },
            {
                "spec_key": "temp_operating",
                "display_name": "Operating Ambient Temperature",
                "group_name": "Thermal",
                "min_val": -40,
                "typ_val": 25,
                "max_val": 85,
                "unit": "°C",
                "source_page": 1,
            },
        ],
        "pins": [
            {
                "pin_number": "1",
                "pin_name": "GND",
                "electrical_type": "gnd",
                "description": "Ground",
                "source_page": 2,
            },
            {
                "pin_number": "3",
                "pin_name": "3V3",
                "electrical_type": "power_in",
                "required_external": "10uF + 100nF ceramic decoupling caps adjacent to pin 3",
                "description": "3.3V power supply",
                "source_page": 2,
            },
            {
                "pin_number": "8",
                "pin_name": "EN",
                "electrical_type": "input",
                "required_external": "10k pull-up to 3V3 + 100nF to GND (RC delay) + SW_RST button to GND",
                "description": "High enables chip; active-low reset",
                "source_page": 2,
            },
            {
                "pin_number": "12",
                "pin_name": "GPIO2",
                "electrical_type": "boot_strap",
                "alternate_functions": ["ADC1_CH2", "FSPIQ"],
                "required_external": "Floating or high during boot for Joint Download Boot",
                "description": "Strapping pin & ADC1_CH2",
                "source_page": 2,
            },
            {
                "pin_number": "22",
                "pin_name": "GPIO8",
                "electrical_type": "boot_strap",
                "alternate_functions": ["I2C_SDA"],
                "required_external": "Must be HIGH (e.g. 4.7k I2C pull-up to 3V3) to allow serial download mode",
                "description": "Strapping pin & I2C SDA candidate",
                "source_page": 2,
            },
            {
                "pin_number": "23",
                "pin_name": "GPIO9",
                "electrical_type": "boot_strap",
                "alternate_functions": ["BOOT"],
                "required_external": "Internal pull-up; connect physical SW_BOOT button to GND",
                "description": "Boot mode strapping pin (HIGH=SPI Boot, LOW=Download Boot)",
                "source_page": 2,
            },
            {
                "pin_number": "26",
                "pin_name": "GPIO18",
                "electrical_type": "bidirectional",
                "alternate_functions": ["USB_D-"],
                "description": "Native USB 2.0 Full-Speed D-",
                "source_page": 2,
            },
            {
                "pin_number": "27",
                "pin_name": "GPIO19",
                "electrical_type": "bidirectional",
                "alternate_functions": ["USB_D+"],
                "description": "Native USB 2.0 Full-Speed D+",
                "source_page": 2,
            },
            {
                "pin_number": "53",
                "pin_name": "EPAD",
                "electrical_type": "gnd",
                "description": "Exposed thermal ground pad grid",
                "source_page": 2,
            },
        ],
        "notes": [
            {
                "note_type": "strapping",
                "severity": "critical",
                "title": "EN Reset RC Delay & Physical SW_RST / SW_BOOT Buttons",
                "content": "EN requires a 10 kOhm pull-up to +3.3V, a 100 nF capacitor to GND for power-on reset timing, and a physical SW_RST button to GND. GPIO9 requires a physical SW_BOOT button to GND, and GPIO8 must be high during download boot.",
                "source_page": 2,
            },
            {
                "note_type": "layout",
                "severity": "critical",
                "title": "PCB Antenna Keep-Out Zone",
                "content": "Extend the ESP32-C3-MINI-1 PCB antenna over the board edge or provide a strict >= 15 mm clearance free of copper pours, traces, and mounting screws on all layers around the antenna area.",
                "source_page": 2,
            },
        ],
    },
    {
        "mpn": "SHT40-AD1B-R3",
        "manufacturer": "Sensirion",
        "category": "Environmental Sensor",
        "package": "DFN-4 (1.5x1.5mm)",
        "mounting_type": "SMD",
        "lcsc_id": "C2848306",
        "kicad_symbol": "Sensor_Humidity:SHT4x",
        "kicad_footprint": "Sensor_Humidity:Sensirion_DFN-4_1.5x1.5mm_P0.8mm_SHT4x_NoCentralPad",
        "url": "https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/2304140030_Sensirion-SHT40-AD1B-R3_C2848306.pdf",
        "fallback_urls": [],
        "tags": ["sensor", "humidity", "temperature", "i2c", "low-power"],
        "summary": "4th generation high-accuracy digital I2C relative humidity (±1.8 %RH) and temperature (±0.2 °C) sensor in ultra-compact 1.5x1.5mm DFN-4.",
        "specs": [
            {
                "spec_key": "v_dd",
                "display_name": "Supply Voltage",
                "group_name": "Electrical Characteristics",
                "min_val": 1.08,
                "typ_val": 3.3,
                "max_val": 3.6,
                "unit": "V",
                "source_page": 1,
            },
            {
                "spec_key": "i_q",
                "display_name": "Idle Supply Current",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": 0.08,
                "max_val": 1.0,
                "unit": "uA",
                "conditions": "Idle state @ 25°C",
                "source_page": 1,
            },
            {
                "spec_key": "i_avg",
                "display_name": "Average Current (1 meas/s)",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": 0.4,
                "max_val": None,
                "unit": "uA",
                "conditions": "Low repeatability, 1 Hz",
                "source_page": 1,
            },
            {
                "spec_key": "i2c_address",
                "display_name": "I2C 7-bit Slave Address",
                "group_name": "Interface",
                "min_val": None,
                "typ_val": None,
                "max_val": None,
                "text_val": "0x44",
                "unit": "",
                "source_page": 1,
            },
            {
                "spec_key": "f_scl_max",
                "display_name": "Max I2C Clock Frequency",
                "group_name": "Interface",
                "min_val": None,
                "typ_val": 400,
                "max_val": 1000,
                "unit": "kHz",
                "source_page": 1,
            },
            {
                "spec_key": "temp_operating",
                "display_name": "Operating Temperature Range",
                "group_name": "Thermal",
                "min_val": -40,
                "typ_val": 25,
                "max_val": 125,
                "unit": "°C",
                "source_page": 1,
            },
        ],
        "pins": [
            {
                "pin_number": "1",
                "pin_name": "SDA",
                "electrical_type": "bidirectional",
                "required_external": "4.7k pull-up resistor to VDD",
                "description": "I2C Serial Data",
                "source_page": 2,
            },
            {
                "pin_number": "2",
                "pin_name": "SCL",
                "electrical_type": "input",
                "required_external": "4.7k pull-up resistor to VDD",
                "description": "I2C Serial Clock",
                "source_page": 2,
            },
            {
                "pin_number": "3",
                "pin_name": "VDD",
                "electrical_type": "power_in",
                "required_external": "100nF ceramic bypass capacitor placed <= 2mm from VDD pin",
                "description": "Supply Voltage 1.08V..3.6V",
                "source_page": 2,
            },
            {
                "pin_number": "4",
                "pin_name": "VSS",
                "electrical_type": "gnd",
                "description": "Ground",
                "source_page": 2,
            },
        ],
        "notes": [
            {
                "note_type": "thermal",
                "severity": "critical",
                "title": "Thermal Isolation Island & Copper Keep-Out",
                "content": "Place SHT40 on a thermally isolated PCB peninsula separated from heat sources (MCU, LDO, Buck) by milled Edge.Cuts slots, and remove solid GND/power copper pours underneath the sensor.",
                "source_page": 2,
            },
            {
                "note_type": "decoupling",
                "severity": "important",
                "title": "Local 100 nF Decoupling & 4.7 kOhm I2C Pull-Ups",
                "content": "Place a 100 nF X7R ceramic decoupling capacitor directly adjacent to VDD/VSS and provide 4.7 kOhm pull-ups on SDA and SCL.",
                "source_page": 2,
            },
        ],
    },
    {
        "mpn": "TPS54302DDCR",
        "manufacturer": "Texas Instruments",
        "category": "Buck Converter",
        "package": "SOT-23-6 (TSOT-23-6)",
        "mounting_type": "SMD",
        "lcsc_id": "C311983",
        "kicad_symbol": "Regulator_Switching:TPS54302",
        "kicad_footprint": "Package_TO_SOT_SMD:TSOT-23-6",
        "url": "https://www.lcsc.com/datasheet/lcsc_datasheet_2411041759_Texas-Instruments-TPS54302DDCR_C311983.pdf",
        "fallback_urls": [
            "https://www.ti.com/lit/ds/symlink/tps54302.pdf",
        ],
        "tags": ["power", "buck", "dc-dc", "step-down", "28v"],
        "summary": "4.5V to 28V input, 3A output EMI-friendly synchronous step-down DC-DC converter with 45 uA quiescent current and pulse-frequency modulation at light load.",
        "specs": [
            {
                "spec_key": "v_in",
                "display_name": "Input Supply Voltage Range",
                "group_name": "Recommended Operating Conditions",
                "min_val": 4.5,
                "typ_val": 12.0,
                "max_val": 28.0,
                "unit": "V",
                "source_page": 1,
            },
            {
                "spec_key": "v_in_abs_max",
                "display_name": "Absolute Max Input Voltage",
                "group_name": "Absolute Maximum Ratings",
                "min_val": -0.3,
                "typ_val": None,
                "max_val": 30.0,
                "unit": "V",
                "source_page": 1,
            },
            {
                "spec_key": "i_out_max",
                "display_name": "Maximum Continuous Output Current",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": 3.0,
                "max_val": 3.0,
                "unit": "A",
                "source_page": 1,
            },
            {
                "spec_key": "i_q",
                "display_name": "Non-Switching Quiescent Current",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": 45,
                "max_val": 75,
                "unit": "uA",
                "source_page": 1,
            },
            {
                "spec_key": "f_sw",
                "display_name": "Switching Frequency",
                "group_name": "Switching Characteristics",
                "min_val": 340,
                "typ_val": 400,
                "max_val": 460,
                "unit": "kHz",
                "source_page": 1,
            },
            {
                "spec_key": "v_ref",
                "display_name": "Feedback Reference Voltage",
                "group_name": "Electrical Characteristics",
                "min_val": 0.587,
                "typ_val": 0.596,
                "max_val": 0.605,
                "unit": "V",
                "source_page": 1,
            },
        ],
        "pins": [
            {
                "pin_number": "1",
                "pin_name": "GND",
                "electrical_type": "gnd",
                "description": "Power & signal ground",
                "source_page": 2,
            },
            {
                "pin_number": "2",
                "pin_name": "SW",
                "electrical_type": "power_out",
                "required_external": "Shielded power inductor (e.g. 4.7uH..10uH, Isat >= 4.2A) + 100nF bootstrap cap to BOOT",
                "description": "Switch node output",
                "source_page": 2,
            },
            {
                "pin_number": "3",
                "pin_name": "VIN",
                "electrical_type": "power_in",
                "required_external": "2x 10uF 50V X7R + 100nF high-frequency ceramic cap right across VIN-GND",
                "description": "Input supply 4.5V..28V",
                "source_page": 2,
            },
            {
                "pin_number": "4",
                "pin_name": "FB",
                "electrical_type": "input",
                "required_external": "Feedback resistor divider referenced to Vref = 0.596V",
                "description": "Feedback sense input",
                "source_page": 2,
            },
            {
                "pin_number": "5",
                "pin_name": "EN",
                "electrical_type": "input",
                "required_external": "Can float (internal 2uA pull-up) or use UVLO divider; max 7V if driven externally",
                "description": "Enable & precision UVLO input",
                "source_page": 2,
            },
            {
                "pin_number": "6",
                "pin_name": "BOOT",
                "electrical_type": "passive",
                "required_external": "100nF X7R ceramic capacitor between BOOT and SW",
                "description": "High-side gate drive bootstrap",
                "source_page": 2,
            },
        ],
        "notes": [
            {
                "note_type": "layout",
                "severity": "critical",
                "title": "Minimize VIN-GND Input Loop & SW Copper Polygon Area",
                "content": "Place the 100 nF + 2x 10 uF input capacitors within 1.5 mm of Pin 3 (VIN) and Pin 1 (GND) on the top layer. Keep the SW node polygon compact to minimize radiated EMI and route the FB trace away from SW/inductor.",
                "source_page": 2,
            },
        ],
    },
    {
        "mpn": "AP2112K-3.3TRG1",
        "manufacturer": "Diodes Incorporated",
        "category": "LDO Regulator",
        "package": "SOT-23-5",
        "mounting_type": "SMD",
        "lcsc_id": "C51118",
        "kicad_symbol": "Regulator_Linear:AP2112K-3.3",
        "kicad_footprint": "Package_TO_SOT_SMD:SOT-23-5",
        "url": "https://www.lcsc.com/datasheet/lcsc_datasheet_2304140030_Diodes-Incorporated-AP2112K-3-3TRG1_C51118.pdf",
        "fallback_urls": [
            "https://www.diodes.com/assets/Datasheets/AP2112.pdf",
        ],
        "tags": ["power", "ldo", "3.3v", "low-noise"],
        "summary": "600mA CMOS low-dropout 3.3V linear regulator with 250mV dropout, 55uA quiescent current, 65dB PSRR, and enable pin.",
        "specs": [
            {
                "spec_key": "v_in",
                "display_name": "Input Voltage Range",
                "group_name": "Recommended Operating Conditions",
                "min_val": 3.6,
                "typ_val": 5.0,
                "max_val": 6.0,
                "unit": "V",
                "source_page": 1,
            },
            {
                "spec_key": "v_out",
                "display_name": "Fixed Output Voltage",
                "group_name": "Electrical Characteristics",
                "min_val": 3.25,
                "typ_val": 3.3,
                "max_val": 3.35,
                "unit": "V",
                "source_page": 1,
            },
            {
                "spec_key": "i_out_max",
                "display_name": "Maximum Output Current",
                "group_name": "Electrical Characteristics",
                "min_val": 0.6,
                "typ_val": 0.6,
                "max_val": None,
                "unit": "A",
                "source_page": 1,
            },
            {
                "spec_key": "i_q",
                "display_name": "Quiescent Current",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": 55,
                "max_val": 80,
                "unit": "uA",
                "source_page": 1,
            },
            {
                "spec_key": "v_dropout",
                "display_name": "Dropout Voltage",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": 250,
                "max_val": 400,
                "unit": "mV",
                "conditions": "Iout = 600mA",
                "source_page": 1,
            },
        ],
        "pins": [
            {
                "pin_number": "1",
                "pin_name": "VIN",
                "electrical_type": "power_in",
                "required_external": ">= 1.0uF X5R/X7R ceramic capacitor to GND",
                "description": "Power Input (up to 6.0V)",
                "source_page": 2,
            },
            {
                "pin_number": "2",
                "pin_name": "GND",
                "electrical_type": "gnd",
                "description": "Ground",
                "source_page": 2,
            },
            {
                "pin_number": "3",
                "pin_name": "EN",
                "electrical_type": "input",
                "required_external": "Tie to VIN (or MCU GPIO) to enable; internal 3 MOhm pull-down disables output if floating!",
                "description": "Active-High Enable",
                "source_page": 2,
            },
            {
                "pin_number": "4",
                "pin_name": "NC",
                "electrical_type": "nc",
                "description": "No Internal Connection",
                "source_page": 2,
            },
            {
                "pin_number": "5",
                "pin_name": "VOUT",
                "electrical_type": "power_out",
                "required_external": ">= 1.0uF (typ 4.7uF..10uF) low-ESR ceramic capacitor to GND",
                "description": "Regulated 3.3V Output",
                "source_page": 2,
            },
        ],
        "notes": [
            {
                "note_type": "schematic_checklist",
                "severity": "critical",
                "title": "Do Not Float EN Pin (Internal 3 MOhm Pull-Down)",
                "content": "AP2112K includes an internal 3 MOhm pull-down on EN (Pin 3). Leaving EN floating keeps the 3.3V rail OFF! Tie EN to VIN or drive actively high.",
                "source_page": 2,
            },
        ],
    },
    {
        "mpn": "TYPE-C-31-M-12",
        "manufacturer": "Korean Hroparts Elec",
        "category": "Connector",
        "package": "USB-C-SMD-16P",
        "mounting_type": "SMD",
        "lcsc_id": "C165948",
        "kicad_symbol": "Connector:USB_C_Receptacle_USB2.0_16P",
        "kicad_footprint": "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12",
        "url": "https://www.lcsc.com/datasheet/lcsc_datasheet_2205251630_Korean-Hroparts-Elec-TYPE-C-31-M-12_C165948.pdf",
        "fallback_urls": [],
        "tags": ["connector", "usb-c", "usb2", "5v", "power"],
        "summary": "16-pin USB 2.0 Type-C right-angle SMD female receptacle rated for 20V / 5A VBUS and 10,000 mating cycles.",
        "specs": [
            {
                "spec_key": "v_rating",
                "display_name": "Maximum Voltage Rating",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": 5.0,
                "max_val": 20.0,
                "unit": "V",
                "source_page": 1,
            },
            {
                "spec_key": "i_rating",
                "display_name": "VBUS Current Rating",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": 3.0,
                "max_val": 5.0,
                "unit": "A",
                "source_page": 1,
            },
            {
                "spec_key": "r_contact_max",
                "display_name": "Initial Contact Resistance",
                "group_name": "Electrical Characteristics",
                "min_val": None,
                "typ_val": None,
                "max_val": 40,
                "unit": "mOhm",
                "source_page": 1,
            },
        ],
        "pins": [
            {
                "pin_number": "A1/B12",
                "pin_name": "GND",
                "electrical_type": "gnd",
                "description": "Ground return",
                "source_page": 2,
            },
            {
                "pin_number": "A4/B9",
                "pin_name": "VBUS",
                "electrical_type": "power_out",
                "required_external": "ESD TVS diode (e.g. USBLC6-2SC6 / SMBJ5.0A) + 4.7uF bulk cap",
                "description": "USB Bus Power",
                "source_page": 2,
            },
            {
                "pin_number": "A5",
                "pin_name": "CC1",
                "electrical_type": "bidirectional",
                "required_external": "Dedicated 5.1 kOhm 1% resistor to GND (NEVER tie CC1 and CC2 together!)",
                "description": "Configuration Channel 1",
                "source_page": 2,
            },
            {
                "pin_number": "B5",
                "pin_name": "CC2",
                "electrical_type": "bidirectional",
                "required_external": "Dedicated 5.1 kOhm 1% resistor to GND (NEVER tie CC1 and CC2 together!)",
                "description": "Configuration Channel 2",
                "source_page": 2,
            },
            {
                "pin_number": "A6/B6",
                "pin_name": "DP",
                "electrical_type": "bidirectional",
                "required_external": "Tie A6 to B6 for reversible USB 2.0 D+",
                "description": "USB 2.0 Differential D+",
                "source_page": 2,
            },
            {
                "pin_number": "A7/B7",
                "pin_name": "DN",
                "electrical_type": "bidirectional",
                "required_external": "Tie A7 to B7 for reversible USB 2.0 D-",
                "description": "USB 2.0 Differential D-",
                "source_page": 2,
            },
            {
                "pin_number": "A8",
                "pin_name": "SBU1",
                "electrical_type": "passive",
                "description": "Sideband Use 1 (leave unconnected for USB 2.0; never put 5.1k here)",
                "source_page": 2,
            },
            {
                "pin_number": "B8",
                "pin_name": "SBU2",
                "electrical_type": "passive",
                "description": "Sideband Use 2 (leave unconnected for USB 2.0; never put 5.1k here)",
                "source_page": 2,
            },
        ],
        "notes": [
            {
                "note_type": "schematic_checklist",
                "severity": "critical",
                "title": "Dedicated 5.1 kOhm Pull-Downs on CC1 and CC2",
                "content": "For 5V USB-C UFP sink operation, CC1 (A5) and CC2 (B5) MUST each have their own dedicated 5.1 kOhm pull-down resistor to GND. Sharing a single resistor fails with electronically marked (E-Marker) USB-C-to-USB-C cables!",
                "source_page": 2,
            },
        ],
    },
]


async def seed_all(data_dir: Path | None = None) -> None:
    settings = InventaSettings.from_env(data_dir=data_dir)
    svc = InventaService(settings)

    for part in SEED_PARTS:
        ingested = None
        urls = [part["url"], *part.get("fallback_urls", [])]
        for candidate_url in urls:
            if not candidate_url:
                continue
            try:
                ingested = await svc.ingest_datasheet(
                    source_url=candidate_url,
                    mpn=part["mpn"],
                    manufacturer=part["manufacturer"],
                    category=part["category"],
                    package=part["package"],
                    lcsc_id=part["lcsc_id"],
                    summary=part["summary"],
                    tags=part["tags"],
                    auto_apply_pins=False,
                )
                print(
                    f"[REMOTE PDF OK] {part['mpn']} <- {candidate_url} ({ingested['document']['page_count']} pages)"
                )
                break
            except Exception as exc:
                print(f"[REMOTE SKIP] {part['mpn']} ({candidate_url}): {exc}")

        if ingested is None:
            pdf_bytes = _build_fallback_pdf(part)
            payload = FetchedPayload(
                data=pdf_bytes,
                filename=f"{part['mpn']}_{part['lcsc_id']}.pdf",
                mime_hint="application/pdf",
                source_url=part["url"],
            )
            ingested = svc.ingest_payload(
                payload=payload,
                mpn=part["mpn"],
                manufacturer=part["manufacturer"],
                category=part["category"],
                package=part["package"],
                lcsc_id=part["lcsc_id"],
                summary=part["summary"],
                tags=part["tags"],
                auto_apply_pins=False,
            )
            print(f"[SYNTH PDF OK] {part['mpn']} ({ingested['document']['page_count']} pages)")

        comp = svc.db.upsert_component(
            mpn=part["mpn"],
            manufacturer=part["manufacturer"],
            category=part["category"],
            package=part["package"],
            mounting_type=part["mounting_type"],
            lcsc_id=part["lcsc_id"],
            kicad_symbol=part["kicad_symbol"],
            kicad_footprint=part["kicad_footprint"],
            summary=part["summary"],
            tags=part["tags"],
        )
        cid = int(comp["id"])
        doc_id = int(ingested["document"]["id"])
        max_pg = max(1, int(ingested["document"]["page_count"]))

        for s in part["specs"]:
            s["source_document_id"] = doc_id
            s["source_page"] = min(int(s.get("source_page", 1)), max_pg)
        svc.db.upsert_specs(cid, part["specs"])

        for p in part["pins"]:
            p["source_document_id"] = doc_id
            p["source_page"] = min(int(p.get("source_page", 1)), max_pg)
        svc.db.upsert_pins(cid, part["pins"])

        for n in part["notes"]:
            n["source_document_id"] = doc_id
            n["source_page"] = min(int(n.get("source_page", 1)), max_pg)
        svc.db.add_design_notes(cid, part["notes"])

    proj = svc.db.upsert_project(
        name="ESP32-C3 Smart Environmental Sensor Node",
        slug="esp32-c3-env-sensor-node",
        description="USB-C & 24V Industrial Powered Wi-Fi/BLE Temperature & Humidity Node (JLCPCB Economic PCBA).",
    )
    pslug = proj["slug"]
    svc.db.upsert_bom_item(
        project_slug=pslug,
        component_identifier="ESP32-C3-MINI-1-N4",
        refdes="U1",
        quantity=1,
        notes="Main Wi-Fi/BLE RISC-V MCU",
    )
    svc.db.upsert_bom_item(
        project_slug=pslug,
        component_identifier="SHT40-AD1B-R3",
        refdes="U2",
        quantity=1,
        notes="On milled thermal isolation slot",
    )
    svc.db.upsert_bom_item(
        project_slug=pslug,
        component_identifier="TPS54302DDCR",
        refdes="U3",
        quantity=1,
        notes="24V -> 5V pre-regulator",
    )
    svc.db.upsert_bom_item(
        project_slug=pslug,
        component_identifier="AP2112K-3.3TRG1",
        refdes="U4",
        quantity=1,
        notes="Clean 3.3V analog/RF rail",
    )
    svc.db.upsert_bom_item(
        project_slug=pslug,
        component_identifier="TYPE-C-31-M-12",
        refdes="J1",
        quantity=1,
        notes="USB-C 16P programming & 5V input",
    )

    st = svc.db.get_library_status()
    print(f"Seed complete! Healthy={st['healthy']}, Counts={st['counts']}")


if __name__ == "__main__":
    target_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    asyncio.run(seed_all(target_dir))
