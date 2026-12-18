#!/usr/bin/python3
"""
Theledora Update Watcher
"""
import asyncio
import sys

import PySide6.QtAsyncio as QtAsyncio
from PySide6.QtCore import QTimer, SLOT, QObject, Slot
from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage, QDBusServiceWatcher
from PySide6.QtWidgets import QApplication, QStyle, QSystemTrayIcon

PROGRAM_NAME = "Theledora Update Watcher"
SERVICE = "org.projectatomic.rpmostree1"
SYSROOT_PATH = "/org/projectatomic/rpmostree1/Sysroot"
SYSROOT_INTERFACE = "org.projectatomic.rpmostree1.Sysroot"
SYSTEMD_SERVICE = "org.freedesktop.systemd1"
SYSTEMD_PATH = "/org/freedesktop/systemd1"
SYSTEMD_MANAGER_INTERFACE = "org.freedesktop.systemd1.Manager"
SYSTEMD_UNIT_INTERFACE = "org.freedesktop.systemd1.Unit"
OS_INTERFACE = "org.projectatomic.rpmostree1.OS"
PROPERTY_INTERFACE = "org.freedesktop.DBus.Properties"

class TrayApplication(QObject):
    def __init__(self, /):
        super().__init__()
        self.application = QApplication.instance()
        self.tray = QSystemTrayIcon()
        self.bus: QDBusConnection = QDBusConnection.systemBus()
        self.last_reported_version = ""
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(500)
        self.timer.timeout.connect(lambda: asyncio.create_task(self.update_tray_icon_status()))
        self.units = {}

    async def get_deployments(self):
        sysroot = QDBusInterface(SERVICE, SYSROOT_PATH, SYSROOT_INTERFACE, self.bus)
        os_path = sysroot.property("Booted").path()
        os = QDBusInterface(SERVICE, os_path, OS_INTERFACE, self.bus)
        booted = os.property("BootedDeployment")
        default = os.property("DefaultDeployment")
        return booted, default

    async def exec(self) -> int:
        assert isinstance(self.application, QApplication)
        self.bus.registerObject("/", self)
        self.tray.setIcon(self.application.style().standardIcon(
            QStyle.StandardPixmap.SP_BrowserReload
        ))
        self.tray.setToolTip("New ostree deployment pending")
        await self.run_monitor()
        await self.update_tray_icon_status()
        quit_event = asyncio.Event()
        self.application.aboutToQuit.connect(quit_event.set)
        return await quit_event.wait()

    async def update_tray_icon_status(self):
        print("Updating tray icon status...")
        booted, default = await self.get_deployments()
        booted_deployment = booted["id"]
        booted_deployment_v = booted["version"]
        print(f"Booted deployment: {booted_deployment} ({booted_deployment_v})")
        default_deployment = default["id"]
        default_deployment_v = default["version"]
        print(f"Default deployment: {default_deployment} ({default_deployment_v})")
        if self.last_reported_version != default_deployment:
            msg = f"Please reboot to apply changes when convenient."
            if booted_deployment == default_deployment:
                print("No update currently available.")
                self.tray.setToolTip("No update currently available.")
                self.tray.hide()
            else:
                if booted_deployment_v == default_deployment_v:
                    self.tray.setToolTip("System update will be applied after reboot")
                else:
                    self.tray.setToolTip(f"System update will be applied after reboot\n\nCurrent version:\n{booted_deployment_v}\nNew version:\n{default_deployment_v}")
                self.tray.show()
                print(msg.replace("\n", " "))
                self.tray.showMessage("System update will be applied after reboot", msg, QSystemTrayIcon.MessageIcon.NoIcon,10000)
            self.last_reported_version = default_deployment
        else:
            print("Tray icon is already correct")
        print("...done")

    async def run_monitor(self):
        # monitor rpm-ostree booted property change
        sysroot = QDBusInterface(SERVICE, SYSROOT_PATH, SYSROOT_INTERFACE, self.bus)
        os_path: str = sysroot.property("Booted").path()
        connected = self.bus.connect(SERVICE, os_path, PROPERTY_INTERFACE, "PropertiesChanged",
                                     self, SLOT("on_properties_changed(QDBusMessage)"))
        if not connected:
            raise RuntimeError(self.bus.lastError().message())
        # monitor ostree dbus service
        watcher = QDBusServiceWatcher(SERVICE, self.bus, QDBusServiceWatcher.WatchModeFlag.WatchForOwnerChange, self)
        connected = watcher.serviceOwnerChanged.connect(self.on_name_owner_changed)
        if not connected:
            raise RuntimeError(self.bus.lastError().message())
        # monitor systemd service changes
        systemd_manager = QDBusInterface(SYSTEMD_SERVICE, SYSTEMD_PATH, SYSTEMD_MANAGER_INTERFACE, self.bus)
        reply = systemd_manager.call("Subscribe")
        if reply.type() == reply.MessageType.ErrorMessage:
            raise RuntimeError(reply.errorMessage())
        for name in ("uupd.service", "uupd-manual.service"):
            reply = systemd_manager.call("LoadUnit", name)
            if reply.type() == reply.MessageType.ErrorMessage:
                raise RuntimeError(reply.errorMessage())
            service_path = reply.arguments()[0].path()
            unit_interface = QDBusInterface(SYSTEMD_SERVICE, service_path, SYSTEMD_UNIT_INTERFACE, self.bus)
            self.units[service_path] = unit_interface
            connected = self.bus.connect(SYSTEMD_SERVICE, service_path, PROPERTY_INTERFACE, "PropertiesChanged",
                                         self, SLOT("on_properties_changed(QDBusMessage)"))
            if not connected:
                raise RuntimeError(self.bus.lastError().message())

    @Slot("QDBusMessage")
    def on_properties_changed(self, message: QDBusMessage):
        interface, _, _ = message.arguments()
        if interface == OS_INTERFACE:
            print(f"Interface properties changed: {interface}")
            self.timer.start()
        elif interface == SYSTEMD_UNIT_INTERFACE:
            path = message.path()
            unit = self.units.get(path)
            if unit and unit.property("ActiveState") == "inactive":
                print(f"Service stopped: {path}")
                self.timer.start()

    @Slot(str, str, str)
    def on_name_owner_changed(self, name: str, old_owner: str, new_owner: str):
        if name == SERVICE and new_owner:
            print(f"Service owner changed")
            self.timer.start()

async def main() -> int:
    return await TrayApplication().exec()

if __name__ == "__main__":
    application = QApplication(sys.argv)
    application.setApplicationName(PROGRAM_NAME)
    application.setQuitOnLastWindowClosed(False)
    QtAsyncio.run(main(), keep_running=True)
