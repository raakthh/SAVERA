import hashlib
from io import BytesIO
from PIL import Image
from supabase import create_client
from django.conf import settings
from core.models import ServiceRequestPhoto

storage = create_client(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY).storage.from_(settings.SUPABASE_STORAGE_BUCKET)

photos = ServiceRequestPhoto.objects.filter(
    service_request__service_request_id="SR-2026-2502"
).order_by("photo_id")

for photo in photos:
    image_bytes = storage.download(photo.storage_path)
    image_hash = hashlib.sha256(image_bytes).hexdigest()
    image = Image.open(BytesIO(image_bytes))
    image.verify()
    print(photo.photo_id, photo.original_filename, len(image_bytes), image_hash)
