const {app, BrowserWindow, ipcMain} = require('electron');
const fs = require('node:fs');
app.setName('org.achmage.InputSourcePro.ProbeElectron');
app.setPath('userData', process.env.ISP_TEST_USER_DATA);
ipcMain.on('test-text', (_, text) => {
  fs.writeFileSync(process.env.ISP_TEST_OUTPUT, JSON.stringify({text}));
});
app.whenReady().then(() => {
  const win = new BrowserWindow({width: 440, height: 160,
    title: 'Input Source Pro Electron input test',
    webPreferences: {nodeIntegration: true, contextIsolation: false}});
  win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(`
    <!doctype html><meta charset="utf-8"><title>Input Source Pro Electron input test</title><style>
    body{font-family:sans-serif;padding:20px}input{font-size:22px;width:95%}</style>
    <input id="test" autofocus placeholder="자동 검증 전용 빈 입력란">
    <script>const {ipcRenderer}=require('electron');
    document.querySelector('input').oninput=e=>ipcRenderer.send('test-text',e.target.value);</script>
  `));
});
app.on('window-all-closed', () => app.quit());
process.stdin.on('end', () => app.quit());
process.stdin.resume();
