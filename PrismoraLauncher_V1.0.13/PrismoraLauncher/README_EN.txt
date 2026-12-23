PRISMORA LAUNCHER V1.0.13 (English guide)

START
 Double-click Start.bat. Python and the required libraries are installed automatically.
 Windows may show "Windows protected your PC": click "More info" -> "Run anyway".

LANGUAGE
 Settings -> Launcher -> Language (Русский / English). On the first start the language follows Windows.

BUILD AN EXE / INSTALLER
 Double-click Build-installer.bat. The program appears in dist\PrismoraLauncher.exe.
 For a setup wizard install Inno Setup (https://jrsoftware.org/isdl.php) and run the file again:
 the installer will be in Output\PrismoraLauncher_Setup.exe.
 Automatic GitHub releases: see INSTRUCTION_EXE.txt (Russian) and .github\workflows\release.yml.

FEATURES
 - Instances (own folder per instance), Fabric / Forge / Vanilla, offline, Microsoft and Ely.by sign-in.
 - Mods, resource packs, shaders and maps from Modrinth and CurseForge (CurseForge needs your own API key).
 - Friends: share an instance code, your friend confirms the mod list and gets the same version and files.
 - Live game log, crash cause detection, safe log copy (tokens are hidden), support report.
 - Tokens are stored in the Windows Credential Manager. Settings are written safely with a backup.

SKIN
 Upload a 64x64 PNG in Settings -> Skin. Microsoft: sent to your account. Offline: applied via CustomSkinLoader
 (Fabric/Forge instances, visible only to you). Ely.by: change the skin on ely.by.

NEW IN v3.0
 - Modrinth modpacks: Mods -> "Modpacks" -> "Install as instance". Files are verified by checksums.
 - Import / export: "+ Add instance" -> "Import from file (.mrpack)" and "Export to file (.mrpack)" on the right.
   Worlds are included only if you tick the box. The .mrpack format also works in other launchers (e.g. Prism).
 - Update check: Settings -> Launcher -> set your GitHub repository (owner/repository) after the first release.
 - NeoForge (Minecraft 1.20.2+). Old versions: Java 8 is downloaded automatically for versions below 1.17; Fabric needs 1.14+.
 - New launcher and exe icon.

NEW IN v3.0
 - New icon on the exe and on the launcher window. If Windows still shows the old icon: rebuild the exe and run Fix-icon.bat.
 - Mods -> "Installed": list, disable / enable / delete. "Check mod updates" finds new versions on Modrinth (worlds are backed up first).
 - Mods -> "Worlds and backups": world backups and restore (restoring creates a new world, the old one is untouched).
 - Servers: status (online, players, version, ping). Screenshots tab. Duplicate instance, search, sort, groups.
 - Per-instance Java path and JVM arguments.

NEW IN v3.0: LIQUID GLASS THEME
 - Settings -> Launcher -> Theme: Prism (calm) or Liquid Glass (frosted glass on a living background).
 - Blurred glass panels, a highlight that follows the cursor, a selection that glides between instances, springy dialogs.
   The background is ui\bg.jpg: replace it with your own picture (same file name).
 - "Enhanced glass effects" adds refraction on the launch button and dialogs and a slowly moving background. Turn it off if it lags.

BANANA ID (tab at the top)
 - Checks the profile and logs without AI, using a rule set: Java, memory, mods, dependencies, conflicts, versions, GPU driver.
 - Every finding has advice and a fix button: switch Java, set memory, disable a mod, find the missing mod.
 - "Support report" copies a report with tokens hidden. A link to get a CurseForge key is there too.

THEMES
 - Settings -> Launcher -> Theme: Prismora (default), Liquid Glass, Banana.
 - The launcher name follows the theme: Prismora Launcher, Liquid Prismora Launcher, Banana Launcher.
 - Banana: dark style with a banana accent, pixel logo and the Monocraft font (Cyrillic supported), calm animations.

LAUNCH ANIMATION
 - While the game starts or files download, a frame-by-frame pixel icon spins above the progress bar: the Y logo, or a banana in the Banana theme.

STARTUP SPLASH
 - When the launcher opens, a frame-by-frame splash plays for about two seconds (Y logo, or a banana in the Banana theme), then the window appears.

STATISTICS (tab at the top)
 - Total playtime, session count, a 14-day chart.
 - Per profile: time, sessions, last played, mods in the last session and the mods you played with the longest.
 - Data is stored in stats.json next to the settings.

DISCORD
 - The launcher shows up in Discord as a game: "In the launcher", and while playing "Playing: profile" with version, loader and mod count.
 - Setup: Settings -> Launcher -> Discord Application ID. Get it at discord.com/developers/applications -> New Application.
   Discord shows the application name as the game name. Icon: Rich Presence -> Art Assets -> upload a 1024x1024 image named logo.
 - The Discord desktop app must be open. "Check connection" shows the status.

MACOS
 - Run: open Start.command (first time: right-click -> Open). Python 3.9 or newer is required.
 - Build the app: in Terminal run bash build-mac.sh. You get dist/Prismora Launcher.app and PrismoraLauncher.dmg.
   Or run Actions -> Release macOS on GitHub.
 - The app is not signed by Apple: on first launch right-click -> Open.
 - Apple-silicon Macs (M1 and newer): game versions 1.19 and newer work out of the box, older ones need an Intel (x64) Java.
 - The CERTIFICATE_VERIFY_FAILED error (Modrinth, CurseForge) is fixed: the launcher uses the certifi certificate bundle.
 - Profile folder: the open-folder button creates mods, config, resourcepacks, shaderpacks, saves, screenshots. Put mods in mods.
 - On Mac the .prismora folder is hidden: press Cmd+Shift+. (period) in Finder to show hidden folders.
 - Data lives in ~/.prismora, passwords are kept in Keychain.

PROFILE ICONS
 - Profiles use pixel blocks instead of letters. Pick one: Edit profile -> Icon. "Auto" picks a block by name.

NO MORE HANGS ON LAUNCH
 - An already installed Fabric or Forge no longer needs the network on every launch. If the servers are unreachable the launcher says so within 12 seconds instead of hanging.

NON-LATIN LETTERS
 - If the data path contains non-Latin letters (for example a Windows user name), the launcher uses Windows short names and passes UTF-8 to Java.
 - Banana ID finds non-Latin letters in mod file names and in the nickname and offers a one-click fix.
 - Last resort: create C:\Prismora, move the contents of .prismora there and set the environment variable PRISMORA_HOME=C:\Prismora.
