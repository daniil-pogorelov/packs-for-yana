from moviepy import ColorClip
from moviepy.video.fx import Crop, Resize

clip = ColorClip(size=(500, 500), color=(255, 0, 0), duration=1)
clip = clip.with_effects([Crop(x1=10, y1=10, x2=100, y2=100)])
clip = clip.with_effects([Crop(x_center=45, y_center=45, width=50, height=50)])
clip = clip.with_effects([Resize(height=100, width=100)])
print("Success. Size:", clip.size)
