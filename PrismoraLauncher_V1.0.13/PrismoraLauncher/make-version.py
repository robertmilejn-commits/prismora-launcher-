"""Создаёт version_info.txt для exe (название, версия, автор в свойствах файла Windows).
Версия берётся из launcher.py, поэтому её не нужно менять в двух местах."""
import re

src = open("launcher.py", encoding="utf-8").read()
v = re.search(r'VERSION = "([^"]+)"', src).group(1)
n = [int(x) for x in re.findall(r"\d+", v)][:4]
n += [0] * (4 - len(n))
t = tuple(n)
text = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Prismora'),
      StringStruct('FileDescription', 'Prismora Launcher'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'PrismoraLauncher'),
      StringStruct('OriginalFilename', 'PrismoraLauncher.exe'),
      StringStruct('ProductName', 'Prismora Launcher'),
      StringStruct('ProductVersion', '{v}'),
      StringStruct('LegalCopyright', 'Prismora')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
open("version_info.txt", "w", encoding="utf-8").write(text)
print("version_info.txt:", v)
