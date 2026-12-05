' Jolt GUI launcher: starts Jolt.exe with its console hidden from the start.
'
' Why this exists: Jolt.exe is a console-subsystem binary (so that
' `Jolt script.jol` prints in a terminal), which means Windows always creates a
' console window when it is started from Explorer. The program hides that
' console itself (jolt.hide_own_console), but only once Python is running -
' PyInstaller extraction takes about a second, and the black window is visible
' during it. WScript.Shell.Run with window style 0 creates the console hidden,
' so there is no flash at all.
'
' Usage (the installer points the shortcuts here):
'     wscript.exe jolt-gui.vbs studio
'     wscript.exe jolt-gui.vbs setup
'
' Keep this file ASCII-only: Windows Script Host reads .vbs as ANSI.

Option Explicit

Dim fso, sh, dir, exe, cmd, i, sub_

Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")

dir = fso.GetParentFolderName(WScript.ScriptFullName)
exe = fso.BuildPath(dir, "Jolt.exe")

If WScript.Arguments.Count > 0 Then
    sub_ = WScript.Arguments.Item(0)
Else
    sub_ = "studio"
End If

cmd = Chr(34) & exe & Chr(34) & " " & sub_
For i = 1 To WScript.Arguments.Count - 1
    cmd = cmd & " " & Chr(34) & WScript.Arguments.Item(i) & Chr(34)
Next

sh.CurrentDirectory = dir
' 0 = hidden window, False = do not wait for it to finish
sh.Run cmd, 0, False
