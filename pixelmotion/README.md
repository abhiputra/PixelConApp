# pixelmotion

Engine animasi loop yang dipakai Animation Editor PixelForge. Tidak bergantung ke UI maupun ke `core/`, jadi bisa dipakai sendiri lewat terminal atau Python.

## Pakai

Terminal:

```
python -m pixelmotion render background.png --character karakter.png -o hasil.gif --bob 3
python -m pixelmotion render gambar.png --mask mask.png -o hasil.gif -o hasil.mp4 --glitch 0.5 --crt 0.6
```

| Opsi | Isi | Fungsi |
|---|---|---|
| `--bob` | 0-8 | tinggi gerak naik-turun karakter, dalam pixel |
| `--ghosting` | 0-1 | jejak di belakang karakter |
| `--echo` | 0-1 | pantulan seluruh gambar ala sinyal TV |
| `--glitch` | 0-1 | potongan baris geser dan warna terpisah |
| `--crt` | 0-1 | scanline, vignette, flicker |
| `--fps` | 10, 12.5, 20, 25 | hanya angka ini yang durasinya tepat di GIF |
| `--frames` | default 20 | panjang satu loop |
| `--canvas` | `story`, `portrait`, `square`, `none` | bingkai MP4 |
| `--pixel-size` | ditebak | gambar sudah diperbesar berapa kali |

Tebakan `--pixel-size` hanya akurat untuk pixel art PNG tanpa dither halus. Untuk gambar dari PixelForge, pakai Animation Editor: hasil export-nya punya titik dither yang lebih kecil dari satu kotak.

## Dari Python

```python
from pixelmotion import Scene, Settings, render_frames, save_gif, save_mp4

scene = Scene.from_image(img, mask=mask, pixel_size=8)   # PIL Image, array, atau path
# atau: Scene.from_layers(background, karakter, pixel_size=8)
anim = render_frames(scene, Settings(bob=2, ghosting=0.4, glitch=0.3, crt=0.5))
save_gif(anim, "hasil.gif")
save_mp4(anim, "hasil.mp4", canvas=(1080, 1920))
```

## Urutan baca kode

1. `scene.py`: gambar masuk, dikembalikan ke grid asli.
2. `layers.py`: karakter dipotong, lubangnya ditambal, lalu digeser.
3. `effects.py`: semua efek. Tiap efek hanya bergantung pada nomor frame, jadi loop-nya mulus.
4. `render.py`: menjalankan efek untuk satu loop.
5. `export.py`: GIF dan MP4.
6. `selection.py`, `cli.py`: alat bantu di sekelilingnya.

Penghubung ke pipeline ada di `core/animation.py`, tampilannya di `ui/animation_editor.py`.

## Tes

```
pip install pytest
python -m pytest
```
