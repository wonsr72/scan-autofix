# -*- coding: utf-8 -*-
"""프로그램 아이콘(installer/app.ico) 만들기: 비뚤어진 회색 종이 앞에 반듯한 흰 종이."""
import os
from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((20, 20, S - 20, S - 20), 200, fill=(23, 92, 128, 255))

back = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(back).rectangle((250, 190, 770, 850), fill=(130, 180, 204, 255))
img.alpha_composite(back.rotate(14, resample=Image.BICUBIC))

d = ImageDraw.Draw(img)
d.rectangle((280, 190, 790, 850), fill=(255, 255, 255, 255))
for i, x2 in enumerate((710, 710, 710, 560)):
    y = 320 + i * 125
    d.rectangle((360, y, x2, y + 50), fill=(23, 92, 128, 255))

out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installer", "app.ico")
img.resize((256, 256), Image.LANCZOS).save(
    out, sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
print(out)
