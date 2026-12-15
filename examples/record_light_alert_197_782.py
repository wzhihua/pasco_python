import csv
import time
from datetime import datetime
from pathlib import Path
from pasco.pasco_ble_device import PASCOBLEDevice

SENSOR_ID = "197-782"
TARGET_MEASUREMENT = "Illuminance"  # 用于阈值判断的主测量项名称
EXTRA_MEASUREMENTS = []  # 如需同时记录其他测量项，可填入列表，例如 ["SolarIrradiance"]
INTERVAL_SECONDS = 1.0

# 阈值设置（设为 None 表示不启用该侧阈值；根据你查到的实际单位与现场光照调整）
LOW_THRESHOLD = 50.0     # 光照低于该值触发“偏暗/遮挡”提示
HIGH_THRESHOLD = 1000.0  # 光照高于该值触发“强光/照射”提示
ALERT_COOLDOWN_SECONDS = 5.0  # 同一类告警的最短间隔（秒），避免每秒重复刷屏

CSV_PATH = Path(f"light_alert_{SENSOR_ID}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")


def on_threshold_event(event_type: str, measurement: str, value: float, unit: str, threshold: float) -> None:
    """
    阈值触发时的联动处理函数。
    event_type: "LOW" 表示低于下限，"HIGH" 表示高于上限
    """
    unit_str = f" {unit}" if unit else ""
    if event_type == "LOW":
        msg = f"[告警-过低] {measurement} = {value}{unit_str} (< 下限 {threshold}{unit_str})"
    else:
        msg = f"[告警-过高] {measurement} = {value}{unit_str} (> 上限 {threshold}{unit_str})"

    print(msg)

    # 如需联动其他程序或设备（例如控制 //code.Node、调用 Webhook 或发送系统通知），可在此补充逻辑。
    # macOS 桌面通知示例（如需启用可取消下方两行注释）：
    # import subprocess
    # subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "PASCO 197-782"'], check=False)


def main():
    all_measurements = [TARGET_MEASUREMENT] + [
        m for m in EXTRA_MEASUREMENTS if m != TARGET_MEASUREMENT
    ]

    sensor = PASCOBLEDevice()
    print(f"正在连接传感器 {SENSOR_ID}...")
    sensor.connect_by_id(SENSOR_ID)

    units = {}
    headers = ["timestamp"]
    for m in all_measurements:
        unit = sensor.get_measurement_unit(m)
        units[m] = unit
        headers.append(f"{m} ({unit})" if unit else m)
    headers.append("alert_status")

    last_alert_time = {"LOW": 0.0, "HIGH": 0.0}

    print(
        f"已连接 | 监控项: {TARGET_MEASUREMENT} | "
        f"下限: {LOW_THRESHOLD} | 上限: {HIGH_THRESHOLD} | CSV: {CSV_PATH}"
    )

    try:
        with CSV_PATH.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(headers)

            while True:
                loop_start = time.monotonic()
                now_dt = datetime.now()
                now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

                values = {}
                for m in all_measurements:
                    values[m] = sensor.read_data(m)

                target_val = values[TARGET_MEASUREMENT]
                alert_status = "NORMAL"

                if target_val is not None:
                    now_mono = time.monotonic()
                    if LOW_THRESHOLD is not None and target_val < LOW_THRESHOLD:
                        alert_status = "LOW"
                        if now_mono - last_alert_time["LOW"] >= ALERT_COOLDOWN_SECONDS:
                            last_alert_time["LOW"] = now_mono
                            on_threshold_event(
                                "LOW",
                                TARGET_MEASUREMENT,
                                target_val,
                                units[TARGET_MEASUREMENT],
                                LOW_THRESHOLD,
                            )
                    elif HIGH_THRESHOLD is not None and target_val > HIGH_THRESHOLD:
                        alert_status = "HIGH"
                        if now_mono - last_alert_time["HIGH"] >= ALERT_COOLDOWN_SECONDS:
                            last_alert_time["HIGH"] = now_mono
                            on_threshold_event(
                                "HIGH",
                                TARGET_MEASUREMENT,
                                target_val,
                                units[TARGET_MEASUREMENT],
                                HIGH_THRESHOLD,
                            )

                row = [now_str] + [values[m] for m in all_measurements] + [alert_status]
                writer.writerow(row)
                f.flush()

                console_parts = [now_str]
                for m in all_measurements:
                    u = units[m]
                    console_parts.append(f"{m}: {values[m]} {u}".strip())
                console_parts.append(f"状态: {alert_status}")
                print(" | ".join(console_parts))

                elapsed = time.monotonic() - loop_start
                time.sleep(max(0.0, INTERVAL_SECONDS - elapsed))

    except KeyboardInterrupt:
        print("\n采集已由用户停止。")
    finally:
        sensor.disconnect()
        print("已断开蓝牙连接。")


if __name__ == "__main__":
    main()