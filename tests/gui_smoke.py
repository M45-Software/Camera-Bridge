"""Exercise Qt controls with a fake service; never touches a real camera/service."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
from unittest.mock import patch

from PyQt5.QtCore import QTimer
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication, QMessageBox, QPushButton, QSystemTrayIcon

root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as directory:
    temp = Path(directory)
    os.environ['XDG_CONFIG_HOME'] = str(temp/'config')
    os.environ['XDG_RUNTIME_DIR'] = str(temp/'runtime')
    os.environ['PATH'] = str(temp) + ':' + os.environ['PATH']
    os.environ['CANON_TEST_CALLS'] = str(temp/'calls')
    os.environ['CANON_TEST_STATE'] = str(temp/'state')
    (temp/'state').write_text('inactive')
    fake = temp/'systemctl'
    fake.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$CANON_TEST_CALLS"
case "$*" in
 *show*) printf 'LoadState=loaded\\nActiveState=%s\\nUnitFileState=disabled\\nEnvironment=CANON_WEBCAM_WIDTH=1920 CANON_WEBCAM_AUTO_TIMEOUT=600\\n' "$(cat "$CANON_TEST_STATE")";;
esac
''')
    fake.chmod(0o755)
    spec = importlib.util.spec_from_file_location('canon_gui', root/'canon-webcam-gui.py')
    gui = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gui)
    gui.COMMAND = str(fake)
    app = QApplication([])
    app.setWindowIcon(QIcon(str(root/'assets/canon-webcam.svg')))
    for name in ('ready','live','live-dim','off','connected','awake','starting','warning'):
        icon = gui.tray_icon(name)
        assert not icon.isNull()
        assert {(s.width(),s.height()) for s in icon.availableSizes()} >= {(16,16),(22,22),(24,24),(32,32)}
    usb = temp/'usb'
    device = usb/'1-2'
    device.mkdir(parents=True)
    for name,value in {'idVendor':'04a9','product':'Canon Printer','busnum':'1','devnum':'5'}.items():
        (device/name).write_text(value)
    assert gui.connected_camera(usb) is None
    interface = usb/'1-2:1.0'
    interface.mkdir()
    (interface/'bInterfaceClass').write_text('06')
    assert gui.connected_camera(usb) == 'usb:001,005'
    assert gui.startup_enabled(gui.AUTOSTART)
    window = gui.Webcam(app)
    def until(predicate):
        deadline = time.monotonic()+5
        while not predicate():
            app.processEvents()
            if time.monotonic()>deadline: raise AssertionError('Qt operation timed out')
            time.sleep(.01)
    def calls(): return (temp/'calls').read_text().splitlines()
    until(lambda:window.initialized and window.poll is None)
    assert window.status.text() == 'Off'
    assert window.fields['WIDTH'].value() == 1920
    assert window.fields['AUTO_TIMEOUT'].value() == 600
    assert window.boot.parent() is window and window.login.parent() is window
    assert window.boot.isChecked() and window.login.isChecked()
    assert window.preferences_tabs.count() == 1 and window.tabs.count() == 2
    assert window.preferences.isAncestorOf(window.fields['AUTO_TIMEOUT'])
    assert window.preferences.isAncestorOf(window.keep_camera_awake)
    assert window.keep_camera_awake.isChecked()
    assert window.advanced.isAncestorOf(window.fields['WIDTH'])
    main_buttons = window.findChildren(QPushButton, options=gui.Qt.FindDirectChildrenOnly)
    assert {'Settings…', 'Camera controls…'} <= {button.text() for button in main_buttons}
    assert {'Close window', 'Quit…'}.isdisjoint(button.text() for button in main_buttons)
    assert not any('Save changes' in b.text() or 'restart' in b.text().lower() for b in window.findChildren(QPushButton))
    assert window.native.isChecked() and not window.fields['WIDTH'].isEnabled()
    assert window.auto_fps.isChecked() and not window.fields['CAMERA_FPS'].isEnabled()
    window.open_settings(); assert window.preferences.isVisible()
    window.open_advanced(); assert window.advanced.isVisible()
    window.preferences.hide(); window.advanced.hide()
    # Startup changes persist independently, including explicit off overrides.
    before=len(calls())
    window.login.setChecked(False)
    assert not gui.startup_enabled(gui.AUTOSTART)
    assert gui.startup_enabled(gui.WEBCAM_AUTOSTART)
    assert 'stop' not in calls()[before:]
    window.legacy_login_enabled=True
    window.boot.setChecked(False)
    until(lambda:not window.busy)
    assert not gui.startup_enabled(gui.WEBCAM_AUTOSTART)
    assert '--user disable canon-webcam.service' in calls()[before:]
    assert 'restart' not in calls()[before:]
    window.login.setChecked(True); window.boot.setChecked(True)
    until(lambda:gui.startup_enabled(gui.AUTOSTART) and gui.startup_enabled(gui.WEBCAM_AUTOSTART))
    # General changes save after the debounce without a Save button.
    window.fields['AUTO_TIMEOUT'].setValue(65)
    until(lambda:gui.CONFIG.exists() and 'AUTO_TIMEOUT=65' in gui.CONFIG.read_text())
    window.auto_pause.setChecked(False)
    until(lambda:'AUTO_TIMEOUT=0' in gui.CONFIG.read_text())
    window.auto_pause.setChecked(True)
    until(lambda:'AUTO_TIMEOUT=65' in gui.CONFIG.read_text())
    window.keep_camera_awake.setChecked(False)
    until(lambda:'KEEP_CAMERA_AWAKE=0' in gui.CONFIG.read_text())
    window.keep_camera_awake.setChecked(True)
    until(lambda:'KEEP_CAMERA_AWAKE=1' in gui.CONFIG.read_text())
    assert window.backend.currentData() == 0
    window.backend.setCurrentIndex(window.backend.findData(2))
    until(lambda:'CAPTURE_BACKEND=2\n' in gui.CONFIG.read_text())
    assert window.current_values()['CAPTURE_BACKEND'] == 2
    window.backend.setCurrentIndex(window.backend.findData(1))
    until(lambda:'CAPTURE_BACKEND=1\n' in gui.CONFIG.read_text())
    window.backend.setCurrentIndex(0)
    until(lambda:'CAPTURE_BACKEND=0\n' in gui.CONFIG.read_text())
    (temp/'state').write_text('active')
    window.refresh(); until(lambda:window.poll is None and window.running)
    window.applied_values=window.current_values()
    before=len(calls())
    window.notifications.setChecked(False)
    until(lambda:'NOTIFICATIONS=0' in gui.CONFIG.read_text())
    assert 'restart' not in calls()[before:]
    assert window.apply_button.isHidden()
    # Picture choices auto-save; only the explicit Apply action reconnects video.
    window.fields['FPS'].setValue(31)
    until(lambda:'FPS=31\n' in gui.CONFIG.read_text())
    assert not window.apply_button.isHidden()
    assert 'restart' not in calls()[before:]
    def cancel_apply():
        dialog=app.activeModalWidget()
        assert isinstance(dialog,QMessageBox)
        assert 'Close your video apps' in dialog.text()
        dialog.button(QMessageBox.Cancel).click()
    QTimer.singleShot(0,cancel_apply)
    window.save_changed_settings()
    assert 'restart' not in calls()[before:]
    assert 'FPS=31\n' in gui.CONFIG.read_text(), 'Cancel keeps auto-saved preferences'
    def accept_apply():
        dialog=app.activeModalWidget()
        assert isinstance(dialog,QMessageBox)
        dialog.apply_button.click()
    QTimer.singleShot(0,accept_apply)
    window.save_changed_settings()
    until(lambda:not window.busy)
    assert 'restart' in calls()[before:]
    assert window.apply_button.isHidden()
    # Tray status and overrides remain explicit, including forced-off state.
    gui.connected_camera=lambda:'usb:001,005'
    window.running=True
    window.update_tray_status('Camera in use',{'camera_frames':10,'clients':[{'name':'OBS'}]})
    assert window.menu_video.text() == 'Sending video to OBS'
    assert window.tray_state == 'live' and window.blink_timer.isActive()
    bright=window.tray.icon().cacheKey(); window.animate_tray()
    assert window.tray.icon().cacheKey()!=bright
    # A vanished USB device overrides stale frame counts and live-view state.
    assert gui.camera_headline('Capturing Canon live view', {'camera_frames':10}, None) == 'Waiting for camera'
    for raw in ('', 'Getting webcam ready', 'Standby: Waiting for a video app. Virtual webcam ready.', 'Camera disconnected'):
        assert gui.camera_headline(raw, {}, None) == 'Waiting for camera'
    assert gui.camera_headline('Capturing Canon live view', {}, 'usb:001,005') == 'Reconnecting…'
    assert gui.camera_headline('Starting camera...', {}, 'usb:001,005') == 'Starting camera…'
    assert gui.camera_headline('Capturing Canon live view', {'camera_frames':10}, 'usb:001,005') == 'Camera in use'
    assert gui.camera_headline('Camera disconnected', {'manual_off':True}, None) == 'Camera kept off'
    gui.connected_camera=lambda:None
    window.update_tray_status('Waiting for camera', {'camera_frames':10})
    assert window.tray_state == 'off' and not window.blink_timer.isActive()
    assert window.menu_camera.text() == 'No camera connected'
    assert window.menu_live_view.text() == 'Live view off'
    assert 'Reconnecting' not in window.tray.toolTip()
    gui.connected_camera=lambda:'usb:001,005'
    window.update_tray_status('Reconnecting…', {'camera_frames':10,'clients':[{'name':'OBS'}]})
    assert window.tray_state == 'warning' and not window.blink_timer.isActive()
    assert window.menu_live_view.text() == 'Reconnecting…'
    assert 'Reconnecting' in window.menu_status.text() and 'Reconnecting' in window.tray.toolTip()
    assert window.menu_video.text() == 'Waiting for camera video'
    gui.connected_camera=lambda:'usb:001,005'
    window.update_tray_status('Camera in use', {'camera_frames':11})
    assert window.tray_state == 'live'
    window.update_tray_status('Ready',{'manual_off':True})
    assert window.menu_live_view.text() == 'Camera kept off'
    assert not window.blink_timer.isActive()
    for label,command in [('Keep camera on','force-start'),('Keep camera off','force-stop'),('Use automatic camera control','auto')]:
        action=next(a for a in window.tray.contextMenu().actions() if a.text()==label)
        action.trigger(); until(lambda:not window.busy)
        assert command in calls()
    notices=[]
    window.tray.showMessage=lambda *args:notices.append(args)
    window.notifications.setChecked(True)
    window.report_problem('Waiting for camera','Turn on your camera when needed')
    assert not notices
    window.report_problem('Camera not responding','Check camera')
    window.report_problem('Camera not responding','Check camera')
    assert len(notices)==1
    window.notifications.setChecked(False)
    window.report_problem('Camera disconnected','Check USB')
    assert len(notices)==1
    # Camera controls are a separate window reachable from both entry points.
    fixture = dict(ok=True, backend='Canon SDK', focus_available=True, fields=[
        dict(name='iso', value=72, display='100', available=True, choices=[dict(value=72,label='100'),dict(value=80,label='200')]),
        dict(name='af_mode', value=0, display='One-shot AF', available=True, choices=[], reason='Use the lens switch'),
        dict(name='movie_servo_af', display='Not available in this camera mode', available=False, choices=[])])
    (temp/'camera-fixture').write_text(json.dumps(fixture))
    helper = temp/'camera-helper.py'
    helper.write_text('''import json,sys,time
from pathlib import Path
root=Path(__file__).parent
request=json.loads(sys.argv[2])
if request.get('operation')=='hang': time.sleep(30)
with (root/'camera-requests').open('a') as log: log.write(json.dumps(request)+'\\n')
data=json.loads((root/'camera-fixture').read_text())
if request.get('operation')=='set':
    if request['value']==999:
        data=dict(ok=False,error='Camera rejected this setting')
    else:
        data['fields'][0]['value']=request['value']
        (root/'camera-fixture').write_text(json.dumps(data))
print(json.dumps(data))
''')
    window.camera_controls = gui.CameraControlsWindow(window)
    panel = window.camera_controls
    panel.helper = helper
    window.camera_controls_button.click()
    until(lambda:panel.process is None)
    assert panel.isVisible() and panel.tabs.count()==3
    assert panel.fields['iso'].isEnabled() and panel.fields['iso'].currentData()==72
    assert not panel.fields['af_mode'].isEnabled() and not panel.fields['movie_servo_af'].isEnabled()
    assert all(button.isEnabled() for button in panel.focus_buttons)
    assert all(json.loads(line)['operation']=='read' for line in (temp/'camera-requests').read_text().splitlines())
    panel.fields['iso'].activated.emit(1)
    until(lambda:panel.process is None)
    assert panel.fields['iso'].currentData()==80 and panel.feedback.text()=='Camera change applied.'
    panel.focus_buttons[1].click()
    until(lambda:panel.process is None)
    assert json.loads((temp/'camera-requests').read_text().splitlines()[-1])['action']=='auto'
    panel.request(dict(operation='set',name='iso',value=999))
    until(lambda:panel.process is None)
    assert panel.feedback.text()=='Camera rejected this setting'
    assert not panel.fields['iso'].isEnabled()
    panel.timeout.setInterval(30)
    panel.request(dict(operation='hang'))
    until(lambda:panel.process is None)
    assert panel.refresh_button.isEnabled() and 'did not respond' in panel.feedback.text()
    panel.timeout.setInterval(10000)
    panel.hide()
    next(a for a in window.tray.contextMenu().actions() if a.text()=='Camera controls…').trigger()
    until(lambda:panel.process is None)
    assert panel.isVisible() and panel.fields['iso'].isEnabled()
    panel.hide()
    # Closing hides; Cancel and Close window in the quit dialog never stop video.
    window.open()
    before=len(calls())
    with patch.object(QSystemTrayIcon, 'isSystemTrayAvailable', return_value=True):
        window.close()
    assert not window.isVisible() and 'stop' not in calls()[before:]
    quit_action = next(action for action in window.tray.contextMenu().actions()
                       if action.text() == 'Quit and stop webcam…')
    def select_quit_button(label):
        def click():
            dialog=app.activeModalWidget()
            assert isinstance(dialog,QMessageBox)
            next(b for b in dialog.buttons() if b.text()==label).click()
        return click
    QTimer.singleShot(0,select_quit_button('Cancel'))
    quit_action.trigger()
    assert not window.quitting and 'stop' not in calls()[before:]
    window.open()
    QTimer.singleShot(0,select_quit_button('Close window'))
    quit_action.trigger()
    assert not window.isVisible() and 'stop' not in calls()[before:]
    quit_calls=[]
    original_quit=app.quit
    app.quit=lambda:quit_calls.append((not window.busy,calls()[-1]))
    QTimer.singleShot(0,select_quit_button('Quit and stop webcam'))
    quit_action.trigger()
    assert window.status.text()=='Closing…'
    until(lambda:bool(quit_calls))
    assert quit_calls==[(True,'stop')]
    app.quit=original_quit
    window.shutdown(); window.tray.hide()
    print('Qt smoke passed: camera controls, autosave, login defaults, deferred apply, tray overrides, and quit confirmation')
