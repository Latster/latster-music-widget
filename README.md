<p align="center">
  <img src="https://i.imgur.com/5hhmpK9.png" alt="Latster_title"/>
</p>

<p align="center">
  <img src="https://i.imgur.com/UDsfnpn.png" alt="Compact Horizontal View" height="240"/>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="https://i.imgur.com/qTHXSkd.png" alt="Expanded Vertical View" height="240"/>
</p>

# Latster Music Widget

A simple, resizable glass music widget for your Linux desktop.  
Built as the first app in the Latster desktop series.

> *Note: This project used [spotify-widget](https://github.com/Umbra-Domini/spotify-widget) as a starting point and was redesigned and expanded into Latster Music Widget.*

---

## What it does

- **Resize it freely:** Drag any edge or corner to make it a small bar or a big desktop card. When you make it tall or square, it automatically switches to a centered layout with the album art.
- **Works with any music app:** Follows **Spotify, YouTube Music, Firefox, Chrome, VLC, and more.** You can pick **auto** or choose a specific player in settings.
- **Themes & glass backdrop:** Comes with **Green**, **Red**, **Blue**, **Album** (matches your album cover), **Minimal**, and **Light** themes, plus an optional blurred album-art background + a full range of customization tools for you to have fun.
- **Stay out of the way:** Lock the position and size so you don't move it by accident, pin it to your desktop wallpaper layer, or set it to auto-hide when nothing is playing.

---

## Install (Ubuntu / Debian, Fedora, Arch)

1. Download the repository:
   ```bash
   git clone https://github.com/Latster/latster-music-widget.git
   cd latster-music-widget
   ```

2. Run the setup script (installs GTK3 / PyGObject dependencies, sets `Ctrl+Alt+S` as the toggle shortcut, and adds the app icon):
   ```bash
   bash install/setup.sh
   ```

   Or install dependencies manually on Ubuntu / Debian:
   ```bash
   sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-keybinder-3.0
   ```

---

## How to use it

```bash
# Start
python3 latster-music-widget.py

# Toggle visibility
python3 latster-music-widget.py toggle

# Settings
python3 latster-music-widget.py settings

# Stop the widget
python3 latster-music-widget.py quit
```

## Start automatically on login (optional)

Create `~/.config/autostart/latster-music-widget.desktop`:

```ini
[Desktop Entry]
Type=Application
Name=Latster Music Widget
Exec=python3 /PATH TO LATSTER MUSIC WIDGET/latster-music-widget.py
Terminal=false
X-GNOME-Autostart-enabled=true
```
---

## License

MIT License — see [LICENSE](LICENSE).
