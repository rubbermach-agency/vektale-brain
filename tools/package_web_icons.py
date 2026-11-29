from pathlib import Path
from PIL import Image, ImageDraw
p = Path('web/icons')
p.mkdir(exist_ok=True)
for size in (192, 512):
    image = Image.new('RGB', (size, size), '#0d141d')
    d = ImageDraw.Draw(image)
    d.polygon([(size*.22,size*.25),(size*.42,size*.72),(size*.58,size*.72),(size*.78,size*.25),(size*.63,size*.25),(size*.5,size*.58),(size*.37,size*.25)], fill='#49c6e5')
    image.save(p / f'icon-{size}.png')
