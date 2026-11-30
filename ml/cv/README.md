# SAVERA – Computer Vision

## 1. Gambaran Umum

Folder ini berisi pengembangan komponen Computer Vision pada proyek SAVERA, yaitu sistem penilaian kerusakan kendaraan yang dirancang untuk mendukung proses penanganan kendaraan pada bidang asuransi dan bengkel otomotif.

Pengembangan Computer Vision berfokus pada analisis gambar kerusakan kendaraan untuk mengidentifikasi area yang mengalami kerusakan, mengklasifikasikan jenis kerusakan, serta menentukan tingkat keparahan kerusakan kendaraan.

## 2. Tujuan Pengembangan

Pengembangan Computer Vision pada proyek SAVERA memiliki beberapa tujuan, yaitu:

- Mengumpulkan dan menyiapkan dataset gambar kerusakan kendaraan.
- Melakukan preprocessing data agar sesuai untuk kebutuhan pemodelan.
- Mengidentifikasi area kerusakan kendaraan menggunakan bounding box.
- Mengembangkan model untuk klasifikasi jenis kerusakan kendaraan.
- Mengembangkan model untuk klasifikasi tingkat keparahan kerusakan.
- Mengintegrasikan komponen model ke dalam satu alur pemrosesan Computer Vision.

## 3. Struktur Folder

```text
cv/
├── notebooks/
│   ├── 01_data_acquisition.ipynb
│   ├── 02_preprocessing_data_cv.ipynb
│   ├── 03_bounding_box.ipynb
│   ├── 04_jenis_kerusakan_model.ipynb
│   ├── 05_severity_model.ipynb
│   └── 06_final_pipeline_savera.ipynb
│
├── data/
│   └── diagnocar_data/
│
├── reports/
│   └── diagnocar_benchmark_v3.html
│
└── README.md
```

## 4. Tahapan Pengembangan

Pengembangan model Computer Vision dilakukan melalui beberapa tahapan berikut:

1. **Data Acquisition**  
   Mengumpulkan dan menyiapkan dataset gambar kerusakan kendaraan sebagai data yang digunakan dalam proses pengembangan model.

2. **Data Preprocessing**  
   Melakukan persiapan dan pengolahan data agar dataset dapat digunakan untuk proses pelatihan model.

3. **Bounding Box**  
   Menyiapkan dan mengolah anotasi bounding box untuk menunjukkan lokasi atau area kerusakan pada gambar kendaraan.

4. **Klasifikasi Jenis Kerusakan**  
   Mengembangkan model untuk mengenali dan mengklasifikasikan jenis kerusakan yang terdapat pada kendaraan.

5. **Klasifikasi Tingkat Keparahan**  
   Mengembangkan model untuk menentukan tingkat keparahan kerusakan kendaraan berdasarkan gambar.

6. **Final Pipeline**  
   Mengintegrasikan komponen Computer Vision yang telah dikembangkan ke dalam satu alur pemrosesan.

## 5. Evaluasi Model

Hasil evaluasi dan pengujian model didokumentasikan pada folder `reports/`. Informasi lebih lanjut mengenai proses pelatihan, hasil pengujian, dan performa model dapat dilihat pada notebook masing-masing.

## 6. Teknologi dan Tools

Teknologi, library, dan tools yang digunakan dalam pengembangan Computer Vision dijelaskan pada masing-masing notebook sesuai dengan tahapan implementasinya.

## 7. Catatan

- Notebook disusun berdasarkan tahapan pengembangan model.
- Dataset disimpan secara terpisah dari notebook untuk memudahkan pengelolaan data.
- Model hasil pelatihan dan file pendukung disimpan pada folder `models/` jika diperlukan.
- Detail implementasi dan hasil eksperimen dapat dilihat pada masing-masing notebook.

---

**SAVERA – Pengembangan Computer Vision**