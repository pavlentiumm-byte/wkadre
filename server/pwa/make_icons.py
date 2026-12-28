"""Generate Wkadre app icons from a local geometric aperture logo."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT=Path(__file__).parent
def icon(size, maskable=False):
    image=Image.new("RGB",(1024,1024),"#3d5447")
    draw=ImageDraw.Draw(image)
    # All foreground details within maskable's central 80% diameter safe zone.
    scale=.87 if maskable else 1
    def point(v): return round(512+(v-512)*scale)
    def box(coords): return tuple(point(x) for x in coords)
    cream="#f4f3ec"
    draw.rounded_rectangle(box((222,222,802,802)),radius=round(96*scale),outline=cream,width=round(35*scale))
    draw.ellipse(box((340,340,684,684)),outline=cream,width=round(34*scale))
    draw.ellipse(box((450,450,574,574)),fill=cream)
    # Asymmetric flash/dot adds a recognizable camera detail.
    draw.ellipse(box((652,282,710,340)),fill=cream)
    return image.resize((size,size),Image.Resampling.LANCZOS)
if __name__=="__main__":
    for name,size,maskable in (("icon-192.png",192,False),("icon-512.png",512,False),("maskable-512.png",512,True),("apple-touch-icon.png",180,False)):
        icon(size,maskable).save(ROOT/name,optimize=True)
