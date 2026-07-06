"""Generate a PNG image with real text for OCR tests."""
from PIL import Image, ImageDraw, ImageFont
import os

OUT = os.path.join(os.path.dirname(__file__), "ocr_sample.png")

def build():
    img = Image.new("RGB", (900, 500), color=(250, 248, 240))
    d = ImageDraw.Draw(img)
    try:
        font_big = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 28)
    except Exception:
        font_big = ImageFont.load_default()
        font = ImageFont.load_default()
    d.text((40, 30), "Photosynthesis Notes", fill=(20, 20, 20), font=font_big)
    d.text((40, 110), "1. Plants convert sunlight to energy.", fill=(30, 30, 30), font=font)
    d.text((40, 160), "2. Chlorophyll absorbs red and blue light.", fill=(30, 30, 30), font=font)
    d.text((40, 210), "3. Produces glucose and oxygen.", fill=(30, 30, 30), font=font)
    d.text((40, 260), "Equation: 6CO2 + 6H2O -> C6H12O6 + 6O2", fill=(30, 30, 30), font=font)
    d.text((40, 320), "Occurs in chloroplasts of leaves.", fill=(30, 30, 30), font=font)
    d.rectangle([(20, 20), (880, 480)], outline=(100, 80, 60), width=3)
    img.save(OUT, "PNG")
    return OUT

if __name__ == "__main__":
    print(build())
