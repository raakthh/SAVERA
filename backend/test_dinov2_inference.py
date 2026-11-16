from PIL import Image
from core.ml_inference import predict_image

print("Membuat gambar uji...", flush=True)

# Gambar RGB sintetis 224 x 224.
image = Image.new(
    "RGB",
    (224, 224),
    color=(120, 140, 160),
)

print("Menjalankan prediksi DINOv2...", flush=True)

result = predict_image(image)

print("\nHASIL PREDIKSI:")
print(result)

# Validasi struktur hasil.
assert "damage" in result
assert "severity" in result

assert result["damage"]["class"] in [
    "bumper_dent",
    "bumper_scratch",
    "door_dent",
    "door_scratch",
    "glass_shatter",
    "head_lamp",
    "tail_lamp",
    "unknown",
]

assert result["severity"]["class"] in [
    "01-minor",
    "02-moderate",
    "03-severe",
]

assert 0 <= result["damage"]["confidence"] <= 100
assert 0 <= result["severity"]["confidence"] <= 100

print("\nPENGUJIAN INFERENSI BERHASIL.")
