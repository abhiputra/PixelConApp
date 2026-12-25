# Kenapa hasil situs itu lebih bagus, dan apa yang berubah di v1.5

Bahan: [pixel-converter](https://pixel-converter.ameniwa.com/en/) versi 1.6.2, dibaca dari kode JavaScript yang dikirim ke browser, lalu dicek dengan menjalankannya pada gambar yang sama.

Situs itu tidak punya lisensi terbuka. Yang diambil cuma idenya, dan ide-ide itu berasal dari paper yang sudah terbit. Kodenya ditulis sendiri dari nol di numpy, dan palet buatan mereka (Sora, Sakura, Cyber, dll.) tidak disalin.

![Perbandingan](compare-v1.5.png)

*16 warna, jumlah blok disetarakan: v1.3 dan v1.5 persis sama, situsnya 200 (atas) dan 171 (bawah) blok.*

## Penyebabnya: urutan kerja v1.3 terbalik

v1.3 membesarkan gambar, menempelkannya ke palet, baru mendither. Situs itu melakukan semuanya di grid kecil (1 pixel = 1 blok), dan pembesaran paling akhir.

| Masalah di v1.3 | Hasil ukur | Di v1.5 |
|---|---|---|
| Dither jalan setelah warna ditempel ke palet, jadi tidak ada sisa warna yang bisa didither | Floyd–Steinberg mengubah **0,0%** pixel | 3–8% di intensitas default, 17–43% di intensitas penuh |
| Dither jalan setelah dibesarkan, jadi titiknya lebih kecil dari blok | Bayer / Blue Noise: hanya **0–14%** blok yang tetap satu warna | **100%** |
| Rata-rata area: outline hitam + kulit = cokelat keruh | Garis setebal 0,62 blok putus jadi rata-rata **1,74** potong | **1,00** (tidak putus) |
| Median Cut membagi warna menurut luas, warna kecil hilang | Syal merah jadi ungu | Syal merah dan iris biru selamat |
| "K-Means" diam-diam jatuh ke Median Cut (libimagequant tidak ada di Pillow biasa) | Hasil dua menu itu identik | K-means sungguhan |
| Preview diskalakan bukan kelipatan bulat | Lebar blok di layar belang | Bulat, selama cukup tempat |

Error warna kuadrat rata-rata, 16 warna (lebih kecil lebih dekat ke asli):

| Gambar | Median Cut | Octree | K-means v1.5 |
|---|---|---|---|
| ilustrasi anime | 278 | 232 | **112** |
| foto astronaut | 561 | 479 | **340** |
| foto kucing | 184 | 208 | **148** |

Dites pada tiga gambar saja, jadi ini petunjuk kuat dan bukan bukti untuk semua gambar.

## Cara kerja situsnya

1. **Ukuran.** Sisi terpanjang dibatasi 600 px, lalu 2–5 px per blok (default 3), jadi sekitar 200 blok. Itu alasan muka selalu masih kebaca. Di v1.5: tombol **AUTO**.
2. **Garis (opsional).** Area gelap ditebalkan dulu supaya outline tipis tidak hilang. Di v1.5: **Line Weight**.
3. **Sampling.** Blok mengikuti bentuk gambar (superpixel SLIC di CIELAB), lalu tiap blok memilih warna dominan, bukan rata-rata. Di v1.5: **Edge-Aware**.
4. **Adjust.** Brightness, contrast, saturation sebelum palet.
5. **Palet.** Preset, atau 16 warna otomatis: histogram 15-bit dipotong menurut variansi, lalu 6 putaran k-means. Palet satu warna (Game Boy, mono) dicocokkan dari terang-gelapnya saja.
6. **Dither.** Untuk tiap warna dicari pasangan warna palet terbaik, lalu pola 2×2 memilih salah satunya. Kekuatan default cuma 0,1: permukaan tetap polos, titik muncul hanya di peralihan.
7. **Bersih-bersih.** Blok nyasar yang sendirian diwarnai ulang.
8. **FX.** Sekitar 8 fps: palette cycle, ghost, dither fade, VHS, CRT, glitch. VHS merusak gambar asli sebelum dipixelkan. Glitch-nya acak murni, jadi loop-nya tidak menyambung. Video direkam langsung dari layar di 10 fps.

**UI.** Desktop ala Windows 95 dengan jendela kecil: ukuran berupa tombol dan bukan slider, palet berupa kotak warna yang bisa langsung diklik, tombol download besar, "Save 1x PNG", editor pixel, dan simpan otomatis. Pelajarannya: pilihan sedikit, default bagus.

## Yang sengaja dibuat beda

- **SLIC lebih kaku** (compactness 45, situsnya 10). Di nilai 10, jendela gedung dan garis lurus jadi bergerigi: kekotakan jendela 0,91, dan 0,95 di nilai 45.
- **Bobot warna diredam** (jumlah pixel pangkat 0,75). K-means polos kadang mengorbankan iris biru demi langit. Peredaman menyelamatkannya di semua ukuran blok yang dites, error-nya naik paling banyak sekitar 5%.
- **Semua FX menyambung saat loop** dan dihitung hanya dari nomor frame.
- **VHS bekerja di gambar yang sudah dibesarkan**, bukan sebelum dipixelkan, supaya grid tetap bisa digerakkan.
- **Kilatan dibatasi 3 kali per detik** untuk glitch dan palette cycle (WCAG 2.3.1).

## Satu mesin untuk STILL dan ANIMATE

```
STILL     make_pixel_art ───────────────────→ finish(jam berhenti)
ANIMATE   make_pixel_art → bob, ghosting … → finish(jam di frame i)
```

Tiap efek menerima "jam". Jam berhenti = hasil still. Dua hal dijaga oleh tes: tujuh FX lama byte-per-byte sama dengan v1.3 untuk input yang sama, dan frame pertama loop identik dengan gambar still.

## Yang belum ada

- Pencocokan warna masih di RGB. OKLab lebih dekat ke mata, terutama untuk kulit dan ungu.
- Belum ada editor pixel, impor palet Lospec, atau simpan otomatis.
- Ukuran di dalam shader memakai pixel output, jadi tampilannya bisa beda antara preview dan export.
- MP4 dengan VHS + grain besar sekali (33 MB untuk 6,4 detik di satu tes), karena noise tidak bisa dikompres.

## Sumber

- Gerstner dkk. 2012, *Pixelated Image Abstraction*, NPAR. [Halaman proyek](https://pixl.cs.princeton.edu/pubs/Gerstner_2012_PIA/index.php)
- Achanta dkk. 2012, *SLIC Superpixels*, IEEE TPAMI 34(11). [EPFL](https://infoscience.epfl.ch/record/177415)
- Kopf, Shamir, Peers 2013, *Content-Adaptive Image Downscaling*, ACM TOG 32(6). [Halaman proyek](https://johanneskopf.de/publications/downscaling)
- Celebi 2011, *Improving the performance of k-means for color quantization*. [arXiv](https://arxiv.org/abs/1101.0395)
- Yliluoma, *Arbitrary-palette positional dithering algorithm*. [Artikel](https://bisqwit.iki.fi/story/howto/dither/jy/)
- Ulichney 1993, *The void-and-cluster method for dither array generation*, SPIE 1913.
