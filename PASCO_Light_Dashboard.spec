# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

# 自动收集 pasco 与 bleak 的所有子模块、数据文件和动态库
pasco_datas, pasco_binaries, pasco_hiddenimports = collect_all('pasco')
bleak_datas, bleak_binaries, bleak_hiddenimports = collect_all('bleak')

a = Analysis(
    ['dashboard_light_197_782.py'],
    pathex=['.'],
    binaries=pasco_binaries + bleak_binaries,
    datas=pasco_datas + bleak_datas,
    hiddenimports=pasco_hiddenimports + bleak_hiddenimports + [
        'bleak.backends.corebluetooth',
        'bleak.backends.corebluetooth.CentralManagerDelegate',
        'bleak.backends.corebluetooth.PeripheralDelegate',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PASCO_Light_Dashboard',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # 保留终端窗口方便查看蓝牙连接状态，确认无误后可改为 False
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='PASCO_Light_Dashboard',
)

app = BUNDLE(
    coll,
    name='PASCO Light Dashboard.app',
    icon=None,  # 如有 .icns 图标文件可填路径，如 'app_icon.icns'
    bundle_identifier='com.zhihua.pasco.lightdashboard',
    info_plist={
        'CFBundleName': 'PASCO Light Dashboard',
        'CFBundleDisplayName': 'PASCO Light Dashboard',
        'CFBundleVersion': '1.0.0',
        'CFBundleShortVersionString': '1.0.0',
        'NSHighResolutionCapable': True,
        # 关键：macOS 蓝牙权限声明，缺此项连接 BLE 会闪退
        'NSBluetoothAlwaysUsageDescription': '需要通过蓝牙连接 PASCO 无线光照传感器并采集实时数据。',
        'NSBluetoothPeripheralUsageDescription': '需要通过蓝牙连接 PASCO 无线光照传感器并采集实时数据。',
    },
)