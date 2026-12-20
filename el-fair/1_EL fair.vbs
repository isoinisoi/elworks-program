Option Explicit
Dim shell, fso, appDir, exePath, localPyDir, cmd
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = appDir

exePath = appDir & "\EL_fair_v1.0.exe"
If fso.FileExists(exePath) Then
  shell.Run """" & exePath & """", 0, False
  WScript.Quit 0
End If

cmd = "pythonw.exe -B """ & appDir & "\widget_app.py"""
shell.Run cmd, 0, False
