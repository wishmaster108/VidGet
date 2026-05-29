#!/bin/bash
# VidGet - Linux Build Script
# Run inside WSL or any Ubuntu/Debian Linux

set -e

echo ""
echo "============================================"
echo "  VidGet - Linux Build"
echo "============================================"
echo ""

# Install Python deps
echo "[1/4] Installing system dependencies..."
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-pip python3-tk python3-venv \
    libgtk-3-dev libglib2.0-dev fuse libfuse2 wget 2>/dev/null || true

echo "[2/4] Installing Python packages..."
pip3 install --upgrade --quiet customtkinter yt-dlp pillow imageio-ffmpeg pyinstaller

echo "[3/4] Building Linux binary with PyInstaller..."
cd "$(dirname "$0")"

pyinstaller \
    --onedir \
    --windowed \
    --name VidGet \
    --hidden-import customtkinter \
    --hidden-import PIL \
    --hidden-import yt_dlp \
    --hidden-import imageio_ffmpeg \
    --collect-all customtkinter \
    --collect-all imageio_ffmpeg \
    -y --clean \
    main.py

echo "[4/4] Creating AppImage..."

# Download AppImage tools if not present
if [ ! -f appimagetool ]; then
    wget -q "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage" \
         -O appimagetool
    chmod +x appimagetool
fi

# Create AppDir structure
rm -rf AppDir
mkdir -p AppDir/usr/bin
mkdir -p AppDir/usr/share/applications
mkdir -p AppDir/usr/share/icons/hicolor/256x256/apps

# Copy built files
cp -r dist/VidGet/* AppDir/usr/bin/

# Create desktop entry
cat > AppDir/VidGet.desktop << 'EOF'
[Desktop Entry]
Name=VidGet
Exec=VidGet
Icon=vidget
Type=Application
Categories=Network;Video;AudioVideo;
Comment=Universal Video Downloader
EOF

cp AppDir/VidGet.desktop AppDir/usr/share/applications/

# Create a simple icon placeholder (white square) if no icon
if [ ! -f assets/icon.png ]; then
    # Create minimal icon using Python
    python3 -c "
from PIL import Image, ImageDraw, ImageFont
img = Image.new('RGBA', (256, 256), '#1976D2')
draw = ImageDraw.Draw(img)
draw.ellipse([40,40,216,216], fill='#42A5F5')
draw.text((88, 95), '↓', fill='white')
img.save('AppDir/usr/share/icons/hicolor/256x256/apps/vidget.png')
" 2>/dev/null || convert -size 256x256 xc:'#1976D2' AppDir/usr/share/icons/hicolor/256x256/apps/vidget.png 2>/dev/null || \
    python3 -c "
open('AppDir/usr/share/icons/hicolor/256x256/apps/vidget.png','wb').write(b'')
" 2>/dev/null
else
    cp assets/icon.png AppDir/usr/share/icons/hicolor/256x256/apps/vidget.png
fi

cp AppDir/usr/share/icons/hicolor/256x256/apps/vidget.png AppDir/.DirIcon

# AppRun script
cat > AppDir/AppRun << 'APPRUN'
#!/bin/bash
HERE="$(dirname "$(readlink -f "${0}")")"
export PATH="${HERE}/usr/bin:${PATH}"
exec "${HERE}/usr/bin/VidGet" "$@"
APPRUN
chmod +x AppDir/AppRun

# Build AppImage
ARCH=x86_64 ./appimagetool AppDir VidGet-x86_64.AppImage

chmod +x VidGet-x86_64.AppImage

echo ""
echo "============================================"
echo "  BUILD COMPLETE"
echo "============================================"
echo ""
echo "  Linux AppImage: VidGet-x86_64.AppImage"
echo ""
echo "  To run on any Linux:"
echo "    chmod +x VidGet-x86_64.AppImage"
echo "    ./VidGet-x86_64.AppImage"
echo ""
