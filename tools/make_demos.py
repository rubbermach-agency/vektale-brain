"""Create four editable, deterministic acceptance-test Scene IR inputs.

Usage: python tools/make_demos.py
These author separate scenes through shared utility constructors, not renderer-specific output.
"""
from __future__ import annotations
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "examples"
W, H, FPS, DURATION = 1280, 720, 24, 15

def obj(identifier, kind, x, y, **extra):
    result = {"id": identifier, "type": kind, "transform": {"x": x, "y": y}}
    result.update(extra)
    return result

def rect(identifier, x, y, w, h, color, **extra):
    return obj(identifier, "rect", x, y, width=w, height=h, fill=color, **extra)
def ellipse(identifier, x, y, w, h, color, **extra):
    return obj(identifier, "ellipse", x, y, width=w, height=h, fill=color, **extra)
def text(identifier, x, y, value, size=34, color="#F7F1FF"):
    return obj(identifier, "text", x, y, text=value, fontSize=size, fill=color)
def layer(identifier, name, objects):
    return {"id": identifier, "name": name, "visible": True, "locked": False, "objects": objects}
def scene(identifier, title, layers):
    return {"format": "vektale-scene", "version": 1, "id": identifier, "name": title,
            "canvas": {"width": W, "height": H, "fps": FPS, "duration": DURATION}, "layers": layers}
def write(name, data):
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

def orbit():
    stars = [ellipse(f"star-{i}", (i*193+41)%W, (i*127+29)%H, 4, 4, "#B7C8FF") for i in range(24)]
    orbit_path = obj("orbit", "path", 0, 0, points=[[640,360],[805,270],[970,360],[805,450]], closed=True, fill=None,
                     stroke={"color":"#6372A8","width":3})
    sun = ellipse("sun", 640, 360, 142, 142, "#FFB83E", keyframes=[{"time":0,"property":"scaleX","value":1},{"time":7.5,"property":"scaleX","value":1.12,"easing":"easeInOut"},{"time":15,"property":"scaleX","value":1}])
    earth = ellipse("earth", 805, 270, 72, 72, "#4AB8FF", keyframes=[{"time":0,"property":"x","value":805},{"time":7.5,"property":"x","value":970,"easing":"easeInOut"},{"time":15,"property":"x","value":805},{"time":0,"property":"y","value":270},{"time":7.5,"property":"y","value":360},{"time":15,"property":"y","value":270}])
    moon = ellipse("moon", 843, 261, 19, 19, "#E7EAF3", keyframes=[{"time":0,"property":"x","value":843},{"time":7.5,"property":"x","value":1008,"easing":"easeInOut"},{"time":15,"property":"x","value":843}])
    return scene("acceptance-science", "Earth's journey around the Sun", [layer("space","Deep space",[rect("sky",640,360,W,H,"#111631"),*stars]),layer("orbit-layer","Orbital path",[orbit_path]),layer("bodies","Celestial bodies",[sun,earth,moon]),layer("labels","Labels",[text("title",640,68,"A YEAR IN MOTION",42,"#FFD166"),text("earth-label",930,208,"EARTH",26),text("sun-label",640,468,"SUN",26),text("caption",640,650,"Gravity shapes the path. Inertia keeps the world moving.",25)])])

def city():
    buildings=[]
    for i in range(9):
        x=70+i*145; h=180+(i*67)%220
        buildings.append(rect(f"tower-{i}",x,570-h/2,120,h,"#27305B"))
        for r in range(3):
            for c in range(2): buildings.append(rect(f"window-{i}-{r}-{c}",x-30+c*50,470-h/2+r*48,16,22,"#F8BC59"))
    # Stylized articulated figure assembled from independently animated shapes.
    character=[ellipse("head",280,330,68,72,"#F3C8A3"),rect("torso",280,425,62,118,"#AF66ED"),
      rect("leg-left",258,528,22,102,"#29365D",keyframes=[{"time":0,"property":"rotation","value":-28},{"time":0.75,"property":"rotation","value":25,"easing":"easeInOut"},{"time":1.5,"property":"rotation","value":-28}]),
      rect("leg-right",302,528,22,102,"#29365D",keyframes=[{"time":0,"property":"rotation","value":25},{"time":0.75,"property":"rotation","value":-28,"easing":"easeInOut"},{"time":1.5,"property":"rotation","value":25}]),
      rect("arm",325,415,18,95,"#F3C8A3",keyframes=[{"time":0,"property":"rotation","value":-20},{"time":1,"property":"rotation","value":35,"easing":"easeInOut"},{"time":2,"property":"rotation","value":-20}])]
    for part in character:
        for f in part.get("keyframes",[]): f["time"] = (f["time"]/2)*DURATION
    character[0]["keyframes"]=[{"time":0,"property":"x","value":120},{"time":15,"property":"x","value":900,"easing":"easeInOut"}]
    character[1]["keyframes"]=[{"time":0,"property":"x","value":120},{"time":15,"property":"x","value":900,"easing":"easeInOut"}]
    # Legs and arm follow the character root; their transforms preserve independent gait articulation.
    for part, offset in zip(character[2:],[-22,22,45]):
        part["keyframes"].extend([{"time":0,"property":"x","value":120+offset},{"time":15,"property":"x","value":900+offset,"easing":"easeInOut"}])
    prop=rect("street-lantern",1020,522,44,62,"#F9C74F",keyframes=[{"time":0,"property":"opacity","value":1},{"time":12,"property":"opacity","value":1},{"time":15,"property":"opacity","value":0,"easing":"easeInOut"}])
    return scene("acceptance-story", "A walk through the city", [layer("night","Night sky",[rect("background",640,360,W,H,"#15162F")]),layer("skyline","Layered city",buildings),layer("street","Street",[rect("ground",640,681,W,78,"#101222"),prop]),layer("hero","Walker",character),layer("type","Story beats",[text("story-title",640,64,"THE LAST LIGHT",42,"#FFCF70"),text("story-sub",640,116,"One small act can change a city's night.",26)])])

def technology():
    nodes=[("request",200,"REQUEST"),("parse",430,"INTERPRET"),("plan",660,"PLAN"),("render",890,"RENDER"),("video",1120,"VIDEO")]
    objects=[rect(f"node-{i}",x,350,150,100,color,stroke={"color":"#EDE7F6","width":3}) for i,(name,x,label),color in zip(range(5),nodes,["#5043B8","#753EB8","#9B46A8","#CE4D8A","#F4765B"])]
    objects += [text(f"label-{i}",x,350,label,19) for i,(name,x,label) in enumerate(nodes)]
    for i in range(4):
        objects.append(obj(f"flow-{i}","path",0,0,points=[[nodes[i][1]+76,350],[nodes[i+1][1]-77,350]],fill=None,stroke={"color":"#6FE7D8","width":6}))
    packet = ellipse("processing-packet",200,490,26,26,"#FFF176")
    packet["keyframes"] = [{"time":0,"property":"x","value":200}]
    packet["keyframes"] += [{"time":t,"property":"x","value":x,"easing":"easeInOut"} for t,x in ((3,430),(6,660),(9,890),(12,1120),(15,1120))]
    objects.append(packet)
    objects += [text("title",640,85,"FROM PROMPT TO PICTURE",42,"#8EF0DD"),text("caption",640,590,"A local pipeline transforms intent into timed scenes and frames.",25)]
    return scene("acceptance-technology","How the local animation pipeline works",[layer("panel","Background",[rect("dark",640,360,W,H,"#111729")]),layer("pipeline","Information flow",objects)])

def general():
    # A previously unused input: kinetic typography over procedural falling ribbons.
    objects=[rect("field",640,360,W,H,"#20132F")]
    for i in range(12):
        x=50+i*106
        objects.append(obj(f"ribbon-{i}","path",0,0,points=[[x,155],[x+30,245],[x-5,360],[x+35,475],[x,565]],fill=None,stroke={"color":["#FC6D6D","#F6C85F","#6DE0CE"][i%3],"width":8}))
    objects += [text("word-one",640,300,"IDEAS",75,"#FFFFFF"),text("word-two",640,395,"TAKE",68,"#EBD7FF"),text("word-three",640,485,"SHAPE",82,"#72F1D2")]
    objects.extend([text("endcard",640,650,"A new INKScript, same renderer.",22,"#C7B5DA")])
    for word, start in (("word-one",-500),("word-two",1800),("word-three",-500)):
        item=next(o for o in objects if o["id"]==word); item["keyframes"]=[{"time":0,"property":"x","value":start},{"time":6,"property":"x","value":640,"easing":"easeInOut"},{"time":15,"property":"x","value":640}]
    return scene("acceptance-general","Ideas take shape",[layer("backdrop","Color field",[objects[0]]),layer("ribbons","Kinetic strokes",objects[1:13]),layer("type","Kinetic type",objects[13:])])

if __name__ == "__main__":
    examples = [("test-a-science.json",orbit()),("test-b-character.json",city()),("test-c-technology.json",technology()),("test-d-generalization.json",general())]
    for name, data in examples:
        write(name,data)
        print(OUT/name)
