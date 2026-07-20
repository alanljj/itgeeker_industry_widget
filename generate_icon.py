from PIL import Image, ImageDraw

W, H = 256, 256
img = Image.new("RGBA", (W, H), (20, 30, 60, 255))
draw = ImageDraw.Draw(img)

draw.rounded_rectangle([20, 20, 236, 236], radius=30, fill=(30, 50, 90, 255))

colors = {"green": (50, 220, 100), "red": (255, 85, 85)}
y = 180
for i, (c, h) in enumerate(
    [("green", 60), ("red", 30), ("green", 80), ("red", 40), ("green", 100)]
):
    x = 50 + i * 40
    draw.rectangle([x, y - h, x + 25, y], fill=colors[c])

draw.polygon([(210, 160), (230, 160), (230, 140)], fill=(50, 220, 100))

img.save("icon.png")
img.save(
    "icon.ico",
    format="ICO",
    sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
)
print("Icon created: icon.ico")
