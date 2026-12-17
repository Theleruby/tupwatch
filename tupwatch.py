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

PROGRAM_NAME = "System Update"
SERVICE = "org.projectatomic.rpmostree1"
SYSROOT_PATH = "/org/projectatomic/rpmostree1/Sysroot"
SYSROOT_INTERFACE = "org.projectatomic.rpmostree1.Sysroot"
OS_INTERFACE = "org.projectatomic.rpmostree1.OS"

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
            if booted_deployment == default_deployment:
                print("No update currently available.")
                self.tray.setToolTip("No update currently available.")
                self.tray.hide()
            else:
                if booted_deployment_v == default_deployment_v:
                    msg = "Changes to layered packages are pending.\nA reboot is required to apply the changes."
                    self.tray.setToolTip("Changes to layered packages are pending")
                    self.tray.show()
                else:
                    msg = f"A system update is pending.\nA reboot is required to apply the changes."
                    self.tray.setToolTip(f"A system update is pending\n\nCurrent version:\n{booted_deployment_v}\nNew version:\n{default_deployment_v}")
                    self.tray.show()
                print(msg.replace("\n", " "))
                self.tray.showMessage("System update pending", msg, QSystemTrayIcon.MessageIcon.NoIcon,10000)
            self.last_reported_version = default_deployment
        print("...done")

    async def run_monitor(self):
        sysroot = QDBusInterface(SERVICE, SYSROOT_PATH, SYSROOT_INTERFACE, self.bus)
        os_path: str = sysroot.property("Booted").path()
        connected = self.bus.connect(SERVICE, os_path, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                     self, SLOT("on_properties_changed(QDBusMessage)"))
        if not connected:
            raise RuntimeError(self.bus.lastError().message())
        watcher = QDBusServiceWatcher(SERVICE, self.bus, QDBusServiceWatcher.WatchModeFlag.WatchForOwnerChange, self)
        connected = watcher.serviceOwnerChanged.connect(self.on_name_owner_changed)
        if not connected:
            raise RuntimeError(self.bus.lastError().message())

    @Slot("QDBusMessage")
    def on_properties_changed(self, message: QDBusMessage):
        interface, changed, invalidated = message.arguments()
        if interface == OS_INTERFACE:
            self.timer.start()

    @Slot(str, str, str)
    def on_name_owner_changed(self, name: str, old_owner: str, new_owner: str):
        if name == SERVICE and new_owner:
            self.timer.start()

async def main() -> int:
    return await TrayApplication().exec()

if __name__ == "__main__":
    application = QApplication(sys.argv)
    application.setApplicationName(PROGRAM_NAME)
    application.setQuitOnLastWindowClosed(False)
    QtAsyncio.run(main(), keep_running=True)
