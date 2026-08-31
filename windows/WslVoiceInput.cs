using System;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace WslVoiceInput
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            bool createdNew;
            Mutex mutex = new Mutex(true, @"Local\WslVoiceInput.GlobalF1", out createdNew);
            if (!createdNew)
            {
                mutex.Dispose();
                return;
            }

            try
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new VoiceInputContext());
            }
            finally
            {
                mutex.ReleaseMutex();
                mutex.Dispose();
            }
        }
    }

    internal sealed class VoiceInputContext : ApplicationContext
    {
        private readonly OverlayForm overlay;
        private readonly NotifyIcon trayIcon;
        private int busy;
        private bool recording;
        private bool disposed;

        public VoiceInputContext()
        {
            overlay = new OverlayForm();
            IntPtr unusedHandle = overlay.Handle;

            ContextMenuStrip menu = new ContextMenuStrip();
            menu.Items.Add("結束語音輸入", null, delegate { ExitThread(); });

            trayIcon = new NotifyIcon();
            trayIcon.Icon = SystemIcons.Information;
            trayIcon.Text = "本機語音輸入：F1";
            trayIcon.ContextMenuStrip = menu;
            trayIcon.Visible = true;

            overlay.ShortcutPressed += delegate { HandleShortcut(); };
            if (!overlay.RegisterF1())
            {
                trayIcon.Visible = false;
                MessageBox.Show(
                    "無法註冊全域 F1。可能有其他程式正在使用這個快捷鍵。",
                    "本機語音輸入",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                ExitThread();
            }
        }

        private void HandleShortcut()
        {
            if (Interlocked.CompareExchange(ref busy, 1, 0) != 0)
            {
                System.Media.SystemSounds.Beep.Play();
                return;
            }

            FocusTarget target = FocusTarget.Capture();
            if (recording)
            {
                overlay.ShowState("◌ 辨識中…", Color.FromArgb(249, 226, 175), 0);
            }
            else
            {
                overlay.ShowState("● 啟動錄音…", Color.FromArgb(243, 139, 168), 0);
            }

            ThreadPool.QueueUserWorkItem(delegate
            {
                string result = null;
                Exception failure = null;
                try
                {
                    result = WslClient.ToggleAndWait();
                }
                catch (Exception ex)
                {
                    failure = ex;
                }

                PostToUi(delegate { CompleteShortcut(result, failure, target); });
            });
        }

        private void CompleteShortcut(string result, Exception failure, FocusTarget target)
        {
            Interlocked.Exchange(ref busy, 0);

            if (failure != null)
            {
                recording = false;
                overlay.ShowState("無法連線到語音服務", Color.FromArgb(243, 139, 168), 3000);
                trayIcon.ShowBalloonTip(
                    3000,
                    "本機語音輸入",
                    failure.Message,
                    ToolTipIcon.Error);
                return;
            }

            string value = (result ?? string.Empty).Trim();
            switch (value)
            {
                case "recording":
                case "already_recording":
                    recording = true;
                    overlay.ShowState("● 錄音中　F1 停止", Color.FromArgb(243, 139, 168), 0);
                    return;
                case "no_speech":
                    recording = false;
                    overlay.ShowState("沒有偵測到語音", Color.FromArgb(249, 226, 175), 1800);
                    return;
                case "too_short":
                    recording = false;
                    overlay.ShowState("錄音時間太短", Color.FromArgb(249, 226, 175), 1800);
                    return;
                case "not_recording":
                    recording = false;
                    overlay.ShowState("目前沒有錄音", Color.FromArgb(249, 226, 175), 1800);
                    return;
                case "transcribing":
                    recording = false;
                    overlay.ShowState("◌ 辨識中…", Color.FromArgb(249, 226, 175), 1800);
                    return;
                case "":
                    recording = false;
                    overlay.ShowState("語音服務沒有回應", Color.FromArgb(243, 139, 168), 2500);
                    return;
            }

            recording = false;
            if (!ClipboardHelper.SetUnicodeText(value))
            {
                overlay.ShowState("無法寫入剪貼簿", Color.FromArgb(243, 139, 168), 2500);
                return;
            }

            if (target.IsStillActive())
            {
                try
                {
                    NativeMethods.SendPaste();
                    overlay.ShowState("✓ 已貼上", Color.FromArgb(166, 227, 161), 1000);
                }
                catch (Exception ex)
                {
                    overlay.ShowState("已複製，但自動貼上失敗", Color.FromArgb(243, 139, 168), 2600);
                    trayIcon.ShowBalloonTip(
                        2600,
                        "自動貼上失敗",
                        ex.Message,
                        ToolTipIcon.Error);
                }
            }
            else
            {
                overlay.ShowState("✓ 已複製，請按 Ctrl+V", Color.FromArgb(166, 227, 161), 2600);
                trayIcon.ShowBalloonTip(
                    2600,
                    "語音辨識完成",
                    "輸入位置已改變，因此只複製到剪貼簿。",
                    ToolTipIcon.Info);
            }
        }

        private void PostToUi(MethodInvoker action)
        {
            if (disposed)
            {
                Interlocked.Exchange(ref busy, 0);
                return;
            }

            try
            {
                overlay.BeginInvoke(action);
            }
            catch (InvalidOperationException)
            {
                Interlocked.Exchange(ref busy, 0);
            }
        }

        protected override void ExitThreadCore()
        {
            if (!disposed)
            {
                disposed = true;
                trayIcon.Visible = false;
                trayIcon.Dispose();
                overlay.Dispose();
            }

            base.ExitThreadCore();
        }
    }


    internal sealed class OverlayForm : Form
    {
        private readonly Label stateLabel;
        private readonly Panel accentLine;
        private readonly System.Windows.Forms.Timer hideTimer;

        public event EventHandler ShortcutPressed;

        public OverlayForm()
        {
            Text = "WslVoiceInputOverlay";
            AutoScaleMode = AutoScaleMode.Dpi;
            BackColor = Color.FromArgb(30, 30, 36);
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            TopMost = true;
            ClientSize = new Size(300, 54);

            accentLine = new Panel();
            accentLine.Dock = DockStyle.Left;
            accentLine.Width = 5;
            Controls.Add(accentLine);

            stateLabel = new Label();
            stateLabel.Dock = DockStyle.Fill;
            stateLabel.Padding = new Padding(16, 0, 8, 0);
            stateLabel.TextAlign = ContentAlignment.MiddleLeft;
            stateLabel.Font = new Font("Microsoft JhengHei UI", 11F, FontStyle.Bold);
            stateLabel.ForeColor = Color.White;
            Controls.Add(stateLabel);

            hideTimer = new System.Windows.Forms.Timer();
            hideTimer.Tick += delegate
            {
                hideTimer.Stop();
                Hide();
            };
        }

        public bool RegisterF1()
        {
            const uint ModNoRepeat = 0x4000;
            const uint VkF1 = 0x70;
            return NativeMethods.RegisterHotKey(Handle, 1, ModNoRepeat, VkF1);
        }

        protected override void WndProc(ref Message message)
        {
            const int WmHotkey = 0x0312;
            if (message.Msg == WmHotkey && message.WParam == new IntPtr(1))
            {
                EventHandler handler = ShortcutPressed;
                if (handler != null)
                {
                    handler(this, EventArgs.Empty);
                }
            }

            base.WndProc(ref message);
        }

        protected override bool ShowWithoutActivation
        {
            get { return true; }
        }

        protected override CreateParams CreateParams
        {
            get
            {
                const int WsExToolWindow = 0x00000080;
                const int WsExNoActivate = 0x08000000;
                CreateParams parameters = base.CreateParams;
                parameters.ExStyle |= WsExToolWindow | WsExNoActivate;
                return parameters;
            }
        }

        public void ShowState(string text, Color accent, int hideAfterMilliseconds)
        {
            hideTimer.Stop();
            stateLabel.Text = text;
            stateLabel.ForeColor = accent;
            accentLine.BackColor = accent;

            IntPtr foreground = NativeMethods.GetForegroundWindow();
            Screen screen = foreground == IntPtr.Zero
                ? Screen.PrimaryScreen
                : Screen.FromHandle(foreground);
            Rectangle area = screen.WorkingArea;
            Location = new Point(area.Right - Width - 20, area.Bottom - Height - 20);

            if (!Visible)
            {
                Show();
            }

            NativeMethods.ShowTopmostWithoutActivation(Handle, Left, Top, Width, Height);

            if (hideAfterMilliseconds > 0)
            {
                hideTimer.Interval = hideAfterMilliseconds;
                hideTimer.Start();
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                NativeMethods.UnregisterHotKey(Handle, 1);
                hideTimer.Dispose();
                stateLabel.Dispose();
                accentLine.Dispose();
            }

            base.Dispose(disposing);
        }
    }

    internal struct FocusTarget
    {
        private readonly IntPtr foregroundWindow;
        private readonly IntPtr focusedControl;

        private FocusTarget(IntPtr foregroundWindow, IntPtr focusedControl)
        {
            this.foregroundWindow = foregroundWindow;
            this.focusedControl = focusedControl;
        }

        public static FocusTarget Capture()
        {
            IntPtr foreground = NativeMethods.GetForegroundWindow();
            return new FocusTarget(foreground, NativeMethods.GetFocusedControl(foreground));
        }

        public bool IsStillActive()
        {
            IntPtr currentForeground = NativeMethods.GetForegroundWindow();
            if (foregroundWindow == IntPtr.Zero || currentForeground != foregroundWindow)
            {
                return false;
            }

            if (focusedControl == IntPtr.Zero)
            {
                return true;
            }

            IntPtr currentFocus = NativeMethods.GetFocusedControl(currentForeground);
            return currentFocus == IntPtr.Zero || currentFocus == focusedControl;
        }
    }

    internal static class ClipboardHelper
    {
        public static bool SetUnicodeText(string text)
        {
            for (int attempt = 0; attempt < 5; attempt++)
            {
                try
                {
                    Clipboard.SetText(text, TextDataFormat.UnicodeText);
                    return true;
                }
                catch (ExternalException)
                {
                    Thread.Sleep(60);
                }
            }

            return false;
        }
    }

    internal static class WslClient
    {
        private const string Arguments = "-d Ubuntu --exec socat -t 30 - TCP:127.0.0.1:19876";

        public static string ToggleAndWait()
        {
            string windowsDirectory = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
            string executable = System.IO.Path.Combine(windowsDirectory, "System32", "wsl.exe");

            ProcessStartInfo startInfo = new ProcessStartInfo();
            startInfo.FileName = executable;
            startInfo.Arguments = Arguments;
            startInfo.UseShellExecute = false;
            startInfo.CreateNoWindow = true;
            startInfo.RedirectStandardInput = true;
            startInfo.RedirectStandardOutput = true;
            startInfo.RedirectStandardError = true;
            startInfo.StandardOutputEncoding = Encoding.UTF8;
            startInfo.StandardErrorEncoding = Encoding.UTF8;

            using (Process process = new Process())
            {
                process.StartInfo = startInfo;
                process.Start();
                process.StandardInput.WriteLine("toggle_wait");
                process.StandardInput.Close();

                string output = process.StandardOutput.ReadToEnd();
                string error = process.StandardError.ReadToEnd();
                if (!process.WaitForExit(45000))
                {
                    process.Kill();
                    throw new TimeoutException("語音辨識超過 45 秒，已停止等待。 ");
                }

                if (process.ExitCode != 0 && string.IsNullOrWhiteSpace(output))
                {
                    throw new InvalidOperationException(
                        string.IsNullOrWhiteSpace(error)
                            ? "WSL 語音服務連線失敗。"
                            : error.Trim());
                }

                return output.Trim();
            }
        }
    }

    internal static class NativeMethods
    {
        private const uint InputKeyboard = 1;
        private const uint KeyEventKeyUp = 0x0002;
        private const ushort VkControl = 0x11;
        private const ushort VkV = 0x56;
        private static readonly IntPtr HwndTopmost = new IntPtr(-1);
        private const uint SwpNoActivate = 0x0010;
        private const uint SwpShowWindow = 0x0040;


        [StructLayout(LayoutKind.Sequential)]
        private struct Input
        {
            public uint Type;
            public InputUnion Data;
        }

        [StructLayout(LayoutKind.Explicit, Size = 32)]
        private struct InputUnion
        {
            [FieldOffset(0)]
            public KeyboardInput Keyboard;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct KeyboardInput
        {
            public ushort VirtualKey;
            public ushort ScanCode;
            public uint Flags;
            public uint Time;
            public UIntPtr ExtraInfo;
        }

        private static readonly Input[] PasteInputs =
        {
            CreateKeyboardInput(VkControl, 0),
            CreateKeyboardInput(VkV, 0),
            CreateKeyboardInput(VkV, KeyEventKeyUp),
            CreateKeyboardInput(VkControl, KeyEventKeyUp),
        };

        [StructLayout(LayoutKind.Sequential)]
        private struct GuiThreadInfo
        {
            public int Size;
            public uint Flags;
            public IntPtr ActiveWindow;
            public IntPtr FocusedWindow;
            public IntPtr CaptureWindow;
            public IntPtr MenuOwnerWindow;
            public IntPtr MoveSizeWindow;
            public IntPtr CaretWindow;
            public Rectangle CaretRectangle;
        }


        [DllImport("user32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool RegisterHotKey(
            IntPtr window,
            int id,
            uint modifiers,
            uint virtualKey);

        [DllImport("user32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool UnregisterHotKey(IntPtr window, int id);

        [DllImport("user32.dll")]
        internal static extern IntPtr GetForegroundWindow();

        [DllImport("user32.dll")]
        private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);

        [DllImport("user32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool GetGUIThreadInfo(uint threadId, ref GuiThreadInfo info);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern uint SendInput(uint inputCount, Input[] inputs, int inputSize);

        [DllImport("user32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool SetWindowPos(
            IntPtr window,
            IntPtr insertAfter,
            int x,
            int y,
            int width,
            int height,
            uint flags);

        internal static IntPtr GetFocusedControl(IntPtr foregroundWindow)
        {
            if (foregroundWindow == IntPtr.Zero)
            {
                return IntPtr.Zero;
            }

            uint processId;
            uint threadId = GetWindowThreadProcessId(foregroundWindow, out processId);
            GuiThreadInfo info = new GuiThreadInfo();
            info.Size = Marshal.SizeOf(typeof(GuiThreadInfo));
            return GetGUIThreadInfo(threadId, ref info) ? info.FocusedWindow : IntPtr.Zero;
        }

        internal static void SendPaste()
        {
            int inputSize = Marshal.SizeOf(typeof(Input));
            if (inputSize != 40)
            {
                throw new InvalidOperationException(
                    "Windows x64 INPUT 結構大小錯誤：" + inputSize);
            }

            uint sent = SendInput((uint)PasteInputs.Length, PasteInputs, inputSize);
            if (sent != PasteInputs.Length)
            {
                int errorCode = Marshal.GetLastWin32Error();
                throw new System.ComponentModel.Win32Exception(
                    errorCode,
                    "Windows 無法送出 Ctrl+V。");
            }
        }

        private static Input CreateKeyboardInput(ushort virtualKey, uint flags)
        {
            Input input = new Input();
            input.Type = InputKeyboard;
            input.Data.Keyboard.VirtualKey = virtualKey;
            input.Data.Keyboard.Flags = flags;
            return input;
        }

        internal static void ShowTopmostWithoutActivation(
            IntPtr window,
            int x,
            int y,
            int width,
            int height)
        {
            SetWindowPos(
                window,
                HwndTopmost,
                x,
                y,
                width,
                height,
                SwpNoActivate | SwpShowWindow);
        }
    }
}
