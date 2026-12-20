"""Generates assets/icon.ico (run automatically by the build)."""
import os

from PIL import Image, ImageDraw

SIZE = 256
img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, SIZE - 8, SIZE - 8), radius=52, fill=(37, 99, 235, 255))
white = (255, 255, 255, 255)
# palm
d.rounded_rectangle((78, 120, 182, 214), radius=34, fill=white)
# four fingers
for i, (x, top) in enumerate(((78, 62), (104, 44), (130, 40), (156, 54))):
    d.rounded_rectangle((x, top, x + 22, 150), radius=11, fill=white)
# thumb
d.rounded_rectangle((44, 128, 92, 152), radius=12, fill=white)

out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
os.makedirs(out, exist_ok=True)
img.save(os.path.join(out, "icon.ico"), sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.save(os.path.join(out, "icon.png"))
print("icon written")
