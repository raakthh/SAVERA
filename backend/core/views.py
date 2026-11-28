from io import BytesIO

from pathlib import Path
from uuid import uuid4
from math import ceil
from django.db.models import F, Sum
from PIL import Image
from supabase import create_client

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

import re

from django.db import connection, transaction
from django.utils import timezone

from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.views import APIView

from .models import (
    ServiceRequest,
    CustomerAccount,
    ServiceRequestPhoto,
    AIPhotoAssessment,
    Inventory,
    InventoryTransaction,
    PurchaseOrder,
    SparePart,
    PPICRecommendation,
    RepairQueue,
    RepairOrder,
    RepairCost,
)

from .serializers import (
    ServiceRequestSerializer,
    CustomerProfileSerializer,
    EmailAuthTokenSerializer,
    InventorySerializer,
    InventoryTransactionSerializer,
    PurchaseOrderSerializer,
    RepairQueueSerializer,
)

from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.permissions import BasePermission
from rest_framework.views import APIView

from .cost_estimation import calculate_service_request_cost

@api_view(["GET"])
@permission_classes([IsAuthenticated])
def health_check(request):
    return Response(
        {
            "success": True,
            "service": "SAVERA API",
            "status": "healthy",
        },
        status=status.HTTP_200_OK,
    )


class RepairCostReferenceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        vehicle_parts = list(
            RepairCost.objects
            .exclude(vehicle_part__isnull=True)
            .exclude(vehicle_part="")
            .values_list("vehicle_part", flat=True)
            .distinct()
            .order_by("vehicle_part")
        )

        damage_types = list(
            RepairCost.objects
            .exclude(damage_type__isnull=True)
            .exclude(damage_type="")
            .values_list("damage_type", flat=True)
            .distinct()
            .order_by("damage_type")
        )

        return Response({
            "success": True,
            "data": {
                "vehicle_parts": vehicle_parts,
                "damage_types": damage_types,
            },
        }, status=status.HTTP_200_OK)


class IsWorkshopStaff(BasePermission):
    message = "Akses hanya diperbolehkan untuk staf bengkel atau admin."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and (user.is_staff or user.is_superuser)
        )

    
class EmailAuthTokenView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = EmailAuthTokenSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        user = serializer.validated_data["user"]
        token, _ = Token.objects.get_or_create(user=user)

        return Response({
            "token": token.key,
            "user": {
                "username": user.get_username(),
                "email": user.email,
                "is_staff": user.is_staff,
                "is_superuser": user.is_superuser,
            },
        }, status=status.HTTP_200_OK)


class ServiceRequestListView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = ServiceRequestSerializer

    def get_queryset(self):
        queryset = ServiceRequest.objects.select_related(
            "customer",
            "vehicle",
        )

        user = self.request.user

        # Staf dan admin dapat mengakses seluruh permintaan servis.
        if user.is_staff or user.is_superuser:
            pass
        else:
            # Pelanggan hanya dapat melihat data miliknya.
            try:
                account = CustomerAccount.objects.get(user=user)
            except CustomerAccount.DoesNotExist:
                return queryset.none()

            queryset = queryset.filter(customer=account.customer)

        # Filter tambahan tidak dapat memperluas hak akses.
        request_status = self.request.query_params.get("status")
        if request_status:
            queryset = queryset.filter(
                request_status__iexact=request_status
            )

        customer_id = self.request.query_params.get("customer_id")
        if customer_id:
            queryset = queryset.filter(customer_id=customer_id)

        return queryset.order_by(
            "-request_date",
            "service_request_id",
        )

    @transaction.atomic
    def perform_create(self, serializer):
        user = self.request.user

        # Pelanggan wajib menggunakan identitas pelanggan yang terhubung
        # ke akun login miliknya.
        if not (user.is_staff or user.is_superuser):
            try:
                account = CustomerAccount.objects.get(user=user)
            except CustomerAccount.DoesNotExist:
                raise ValidationError({
                    "detail": (
                        "Akun belum terhubung dengan data pelanggan. "
                        "Hubungi admin bengkel."
                    )
                })

            submitted_customer = serializer.validated_data.get("customer")

            if (
                submitted_customer is None
                or submitted_customer.customer_id != account.customer_id
            ):
                raise ValidationError({
                    "customer_id": (
                        "Permintaan servis hanya dapat dibuat "
                        "untuk akun pelanggan sendiri."
                    )
                })

        # Buat ID dengan format SR-TAHUN-NOMOR.
        # Advisory lock mencegah dua transaksi menghitung nomor
        # berikutnya secara bersamaan untuk tahun yang sama.
        year = timezone.localdate().year

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s, %s)",
                [year, 1],
            )

        existing_ids = ServiceRequest.objects.filter(
            service_request_id__startswith=f"SR-{year}-"
        ).values_list("service_request_id", flat=True)

        max_number = 0

        for existing_id in existing_ids:
            match = re.fullmatch(
                rf"SR-{year}-(\d+)",
                existing_id or "",
            )
            if match:
                max_number = max(max_number, int(match.group(1)))

        new_id = f"SR-{year}-{max_number + 1:04d}"

        request_date = serializer.validated_data.get("request_date")

        vehicle = serializer.validated_data["vehicle"]


        serializer.save(
            service_request_id=new_id,
            request_date=request_date or timezone.localdate(),
            request_status="Submitted",
            workshop_notes=None,
            initial_estimated_cost=None,
            brand=vehicle.brand,
            model=vehicle.model,
            year=vehicle.year,
            plate_number=vehicle.plate_number,
        )


class ServiceRequestDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = ServiceRequestSerializer
    lookup_field = "service_request_id"

    def get_queryset(self):
        queryset = ServiceRequest.objects.select_related(
            "customer",
            "vehicle",
        )

        user = self.request.user

        if user.is_staff or user.is_superuser:
            return queryset

        try:
            account = CustomerAccount.objects.get(user=user)
        except CustomerAccount.DoesNotExist:
            return queryset.none()

        return queryset.filter(customer=account.customer)


class ServiceRequestPhotosView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    MAX_PHOTOS = 6
    MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB

    ALLOWED_EXTENSIONS = {
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
        ".png": "PNG",
        ".webp": "WEBP",
    }

    CONTENT_TYPES = {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
    }

    def get_service_request(self, request, service_request_id):
        queryset = ServiceRequest.objects.all()

        if not (request.user.is_staff or request.user.is_superuser):
            try:
                account = request.user.customer_account
            except CustomerAccount.DoesNotExist:
                raise PermissionDenied(
                    "Akun belum terhubung dengan data pelanggan."
                )

            queryset = queryset.filter(
                customer_id=account.customer_id
            )

        return get_object_or_404(
            queryset,
            service_request_id=service_request_id,
        )

    def get(self, request, service_request_id):
        service_request = self.get_service_request(
            request, service_request_id
        )

        photos = service_request.photos.all()
        storage = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SECRET_KEY,
        ).storage.from_(settings.SUPABASE_STORAGE_BUCKET)

        results = []

        for photo in photos:
            try:
                signed_result = storage.create_signed_url(
                    photo.storage_path,
                    3600,
                )
                signed_url = (
                    signed_result.get("signedURL")
                    or signed_result.get("signedUrl")
                )
            except Exception:
                return Response(
                    {"detail": "Gagal membuat URL foto sementara."},
                    status=status.HTTP_502_BAD_GATEWAY,
                )

            results.append({
                "photo_id": photo.photo_id,
                "service_request_id": service_request.service_request_id,
                "original_filename": photo.original_filename,
                "content_type": photo.content_type,
                "file_size": photo.file_size,
                "uploaded_at": photo.uploaded_at,
                "url": signed_url,
            })

        return Response({"photos": results})

    def post(self, request, service_request_id):
        service_request = self.get_service_request(
            request, service_request_id
        )

        is_staff = request.user.is_staff or request.user.is_superuser

        if not is_staff and service_request.request_status != "Submitted":
            return Response(
                {
                    "detail": (
                        "Foto hanya dapat ditambahkan ketika "
                        "permintaan servis berstatus Submitted."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        uploaded_file = request.FILES.get("photo")

        if uploaded_file is None:
            return Response(
                {"photo": "File foto wajib disertakan."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if uploaded_file.size == 0:
            return Response(
                {"photo": "File foto kosong."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if uploaded_file.size > self.MAX_FILE_SIZE:
            return Response(
                {"photo": "Ukuran foto maksimal 5 MB."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        extension = Path(uploaded_file.name).suffix.lower()
        expected_format = self.ALLOWED_EXTENSIONS.get(extension)

        if expected_format is None:
            return Response(
                {"photo": "Format foto harus JPG, JPEG, PNG, atau WebP."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            uploaded_file.seek(0)
            image = Image.open(uploaded_file)
            actual_format = image.format
            image.verify()
            uploaded_file.seek(0)
        except Exception:
            return Response(
                {"photo": "File bukan gambar yang valid."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if actual_format != expected_format:
            return Response(
                {"photo": "Ekstensi file tidak sesuai dengan isi gambar."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if service_request.photos.count() >= self.MAX_PHOTOS:
            return Response(
                {"photo": "Maksimal 6 foto per permintaan servis."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        content_type = self.CONTENT_TYPES[actual_format]
        storage_path = (
            f"service-requests/{service_request.service_request_id}/"
            f"{uuid4().hex}{extension}"
        )

        try:
            storage = create_client(
                settings.SUPABASE_URL,
                settings.SUPABASE_SECRET_KEY,
            ).storage.from_(settings.SUPABASE_STORAGE_BUCKET)

            storage.upload(
                storage_path,
                uploaded_file.read(),
                file_options={
                    "content-type": content_type,
                    "upsert": "false",
                },
            )
        except Exception as exc:
            import traceback

            print(
                "[SUPABASE STORAGE UPLOAD ERROR]",
                repr(exc),
                flush=True,
            )
            traceback.print_exc()

            return Response(
                {"detail": "Gagal mengunggah foto ke Storage."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        try:
            photo = ServiceRequestPhoto.objects.create(
                service_request=service_request,
                storage_path=storage_path,
                original_filename=Path(uploaded_file.name).name[:255],
                content_type=content_type,
                file_size=uploaded_file.size,
                uploaded_by=request.user,
            )

            service_request.photo_count = service_request.photos.count()
            service_request.save(update_fields=["photo_count"])

        except Exception:
            # Hapus file Storage jika penyimpanan metadata gagal.
            try:
                storage.remove([storage_path])
            except Exception:
                pass

            return Response(
                {"detail": "Gagal menyimpan metadata foto."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {
                "message": "Foto berhasil diunggah.",
                "photo": {
                    "photo_id": photo.photo_id,
                    "service_request_id": service_request.service_request_id,
                    "original_filename": photo.original_filename,
                    "content_type": photo.content_type,
                    "file_size": photo.file_size,
                    "uploaded_at": photo.uploaded_at,
                },
            },
            status=status.HTTP_201_CREATED,
        )


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            account = CustomerAccount.objects.select_related(
                "customer"
            ).get(user=request.user)

        except CustomerAccount.DoesNotExist:
            return Response(
                {
                    "detail": (
                        "Akun ini belum terhubung "
                        "dengan data customer."
                    )
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        customer = account.customer

        return Response(
            {
                "user": {
                    "username": request.user.get_username(),
                    "email": request.user.email,
                    "is_staff": request.user.is_staff,
                    "is_superuser": request.user.is_superuser,
                },
                "customer": CustomerProfileSerializer(
                    customer
                ).data,
            },
            status=status.HTTP_200_OK,
        )



class ServiceRequestPhotoPredictView(ServiceRequestPhotosView):
    """
    API untuk memprediksi jenis kerusakan dan severity
    dari foto yang sudah tersimpan di Supabase Storage.
    """

    http_method_names = ["post", "options"]

    def post(self, request, service_request_id, photo_id):

        # =================================================
        # 1. VALIDASI SERVICE REQUEST DAN HAK AKSES
        # =================================================

        service_request = self.get_service_request(
            request,
            service_request_id,
        )

        # =================================================
        # 2. VALIDASI FOTO MILIK SERVICE REQUEST
        # =================================================

        photo = get_object_or_404(
            ServiceRequestPhoto.objects.filter(
                service_request=service_request,
            ),
            photo_id=photo_id,
        )

        # =================================================
        # 3. DOWNLOAD FOTO DARI SUPABASE STORAGE
        # =================================================

        try:
            storage = create_client(
                settings.SUPABASE_URL,
                settings.SUPABASE_SECRET_KEY,
            ).storage.from_(
                settings.SUPABASE_STORAGE_BUCKET
            )

            image_bytes = storage.download(
                photo.storage_path
            )

        except Exception:
            return Response(
                {
                    "success": False,
                    "detail": "Gagal mengambil foto dari Storage.",
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # =================================================
        # 4. BUKA DAN VALIDASI GAMBAR
        # =================================================

        try:
            image = Image.open(
                BytesIO(image_bytes)
            )

            image.load()
            image = image.convert("RGB")

        except Exception:
            return Response(
                {
                    "success": False,
                    "detail": "File foto tidak valid atau rusak.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


        # =================================================
        # 5. JALANKAN INFERENSI YOLO + DINOv2
        # =================================================

        try:
            from .ml_inference import (
                predict_image,
                YOLO_CHECKPOINT,
                PART_CHECKPOINT,
                SEVERITY_CHECKPOINT,
            )

            prediction = predict_image(image)

        except Exception:
            return Response(
                {
                    "success": False,
                    "detail": (
                        "Model prediksi belum dapat dijalankan. "
                        "Silakan coba kembali."
                    ),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # =================================================
        # 6. SIMPAN HASIL PREDIKSI KE DATABASE
        # =================================================

        try:
            assessment = AIPhotoAssessment.objects.create(
                photo=photo,
                image_width=image.width,
                image_height=image.height,
                detections=prediction.get("detections", []),
                severity=prediction.get("severity"),
                description=prediction.get("description"),
                model_versions={
                    "yolo": YOLO_CHECKPOINT.name,
                    "dinov2_part": PART_CHECKPOINT.name,
                    "dinov2_severity": SEVERITY_CHECKPOINT.name,
                },
            )

        except Exception as exc:
            import traceback

            print(
                "[AIPhotoAssessment] Gagal menyimpan hasil:",
                repr(exc),
                flush=True,
            )
            traceback.print_exc()

            return Response(
                {
                    "success": False,
                    "detail": (
                        "Prediksi berhasil dijalankan, "
                        "tetapi hasilnya gagal disimpan ke database."
                    ),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # =================================================
        # 7. KEMBALIKAN HASIL PREDIKSI
        # =================================================

        return Response(
            {
                "success": True,
                "assessment_id": assessment.assessment_id,
                "service_request_id": (
                    service_request.service_request_id
                ),
                "photo_id": photo.photo_id,
                "original_filename": photo.original_filename,
                "prediction": prediction,
                "created_at": assessment.created_at,
                "note": (
                    "Hasil prediksi merupakan estimasi awal "
                    "dan perlu divalidasi oleh mekanik."
                ),
            },
            status=status.HTTP_200_OK,
        )



class ServiceRequestAIAssessmentsView(ServiceRequestPhotosView):
    """
    API untuk membaca seluruh riwayat hasil analisis AI
    dari foto dalam satu service request.
    """

    http_method_names = ["get", "options"]

    def get(self, request, service_request_id):
        # Validasi service request dan hak akses pengguna.
        service_request = self.get_service_request(
            request,
            service_request_id,
        )

        # Ambil seluruh hasil analisis AI untuk service request.
        assessments = (
            AIPhotoAssessment.objects
            .filter(photo__service_request=service_request)
            .select_related("photo")
            .order_by("-created_at")
        )

        data = [
            {
                "assessment_id": assessment.assessment_id,
                "photo_id": assessment.photo_id,
                "original_filename": (
                    assessment.photo.original_filename
                ),
                "image_width": assessment.image_width,
                "image_height": assessment.image_height,
                "detections": assessment.detections,
                "severity": assessment.severity,
                "description": assessment.description,
                "model_versions": assessment.model_versions,
                "created_at": assessment.created_at,
            }
            for assessment in assessments
        ]

        return Response(
            {
                "success": True,
                "service_request_id": (
                    service_request.service_request_id
                ),
                "total": len(data),
                "assessments": data,
            },
            status=status.HTTP_200_OK,
        )



class InventoryListView(APIView):
    permission_classes = [IsWorkshopStaff]

    def get(self, request):
        queryset = Inventory.objects.select_related(
            "part"
        ).order_by("part_id")

        serializer = InventorySerializer(queryset, many=True)

        return Response({
            "success": True,
            "total": queryset.count(),
            "data": serializer.data,
        }, status=status.HTTP_200_OK)


class InventoryTransactionListCreateView(APIView):
    permission_classes = [IsWorkshopStaff]

    def get(self, request):
        queryset = InventoryTransaction.objects.select_related(
            "part"
        ).order_by("-transaction_date", "-transaction_id")

        part_id = request.query_params.get("part_id")
        transaction_type = request.query_params.get("transaction_type")

        if part_id:
            queryset = queryset.filter(part_id=part_id)

        if transaction_type:
            queryset = queryset.filter(
                transaction_type=transaction_type.upper()
            )

        serializer = InventoryTransactionSerializer(
            queryset,
            many=True,
        )

        return Response({
            "success": True,
            "total": queryset.count(),
            "data": serializer.data,
        }, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = InventoryTransactionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        part = data["part"]
        transaction_type = data["transaction_type"]
        quantity = data["quantity"]

        with transaction.atomic():
            inventory = Inventory.objects.select_for_update().filter(
                part_id=part.pk
            ).first()

            if inventory is None:
                return Response({
                    "success": False,
                    "message": (
                        f"Data inventory untuk part {part.pk} tidak ditemukan."
                    ),
                }, status=status.HTTP_404_NOT_FOUND)

            current_stock = inventory.current_stock

            if (
                transaction_type == "STOCK_OUT"
                and current_stock < quantity
            ):
                return Response({
                    "success": False,
                    "message": "Stok tidak mencukupi.",
                    "current_stock": current_stock,
                    "requested_quantity": quantity,
                }, status=status.HTTP_400_BAD_REQUEST)

            if transaction_type == "STOCK_IN":
                new_stock = current_stock + quantity
            else:
                new_stock = current_stock - quantity

            inventory.current_stock = new_stock
            inventory.last_updated = timezone.localdate()

            inventory.save(update_fields=[
                "current_stock",
                "last_updated",
            ])

            unit_cost = data.get("unit_cost")

            if unit_cost is None:
                unit_cost = inventory.unit_cost

            transaction_record = serializer.save(
                transaction_id=f"TRX{uuid4().hex[:12].upper()}",
                transaction_date=timezone.localdate(),
                part_name=inventory.part_name or part.part_name,
                unit=inventory.unit,
                balance_after=new_stock,
                unit_cost=unit_cost,
                total_cost=unit_cost * quantity,
            )

        return Response({
            "success": True,
            "message": (
                "Stok berhasil ditambahkan."
                if transaction_type == "STOCK_IN"
                else "Stok berhasil dikurangi."
            ),
            "transaction": InventoryTransactionSerializer(
                transaction_record
            ).data,
            "inventory": {
                "part_id": part.pk,
                "current_stock": new_stock,
            },
        }, status=status.HTTP_201_CREATED)


class PurchaseOrderListCreateView(APIView):
    permission_classes = [IsWorkshopStaff]

    def get(self, request):
        queryset = PurchaseOrder.objects.select_related(
            "supplier",
            "part",
        ).order_by("-po_date", "-po_id")

        status_filter = request.query_params.get("status")
        part_id = request.query_params.get("part_id")
        supplier_id = request.query_params.get("supplier_id")

        if status_filter:
            queryset = queryset.filter(
                status__iexact=status_filter
            )

        if part_id:
            queryset = queryset.filter(part_id=part_id)

        if supplier_id:
            queryset = queryset.filter(supplier_id=supplier_id)

        serializer = PurchaseOrderSerializer(
            queryset,
            many=True,
        )

        return Response({
            "success": True,
            "total": queryset.count(),
            "data": serializer.data,
        }, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = PurchaseOrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        supplier = data["supplier"]
        part = data["part"]
        quantity = data["quantity"]
        unit_cost = data["unit_cost"]

        total_cost = unit_cost * quantity

        po_id = (
            f"PO-{timezone.localdate().year}-"
            f"{uuid4().hex[:8].upper()}"
        )

        with transaction.atomic():
            purchase_order = serializer.save(
                po_id=po_id,
                po_date=timezone.localdate(),
                part_name=part.part_name,
                brand=part.brand,
                model=part.model,
                vehicle_part=part.vehicle_part,
                unit=part.unit,
                total_cost=total_cost,
                po_type=data.get("po_type") or "Normal",
                status="Open",
                received_quantity=0,
                received_date=None,
            )

        return Response({
            "success": True,
            "message": "Purchase Order berhasil dibuat.",
            "data": PurchaseOrderSerializer(
                purchase_order
            ).data,
        }, status=status.HTTP_201_CREATED)



class PurchaseOrderReceiveView(APIView):
    permission_classes = [IsWorkshopStaff]

    def post(self, request, po_id):
        quantity = request.data.get("quantity")

        # Validasi jumlah penerimaan
        if (
            isinstance(quantity, bool)
            or not isinstance(quantity, int)
            or quantity <= 0
        ):
            return Response({
                "success": False,
                "message": "Quantity harus berupa bilangan bulat lebih dari 0.",
            }, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            # Kunci PO agar tidak diproses bersamaan
            purchase_order = (
                PurchaseOrder.objects
                .select_for_update()
                .filter(pk=po_id)
                .first()
            )

            if purchase_order is None:
                return Response({
                    "success": False,
                    "message": "Purchase Order tidak ditemukan.",
                }, status=status.HTTP_404_NOT_FOUND)

            if purchase_order.status != "Open":
                return Response({
                    "success": False,
                    "message": "Hanya PO berstatus Open yang dapat diterima.",
                    "current_status": purchase_order.status,
                }, status=status.HTTP_400_BAD_REQUEST)

            remaining_quantity = (
                purchase_order.quantity
                - purchase_order.received_quantity
            )

            if quantity > remaining_quantity:
                return Response({
                    "success": False,
                    "message": "Jumlah penerimaan melebihi sisa pesanan.",
                    "remaining_quantity": remaining_quantity,
                    "requested_quantity": quantity,
                }, status=status.HTTP_400_BAD_REQUEST)

            # Kunci inventory untuk sparepart terkait
            inventory = (
                Inventory.objects
                .select_for_update()
                .filter(part_id=purchase_order.part_id)
                .first()
            )

            if inventory is None:
                return Response({
                    "success": False,
                    "message": (
                        "Data inventory untuk sparepart "
                        f"{purchase_order.part_id} tidak ditemukan."
                    ),
                }, status=status.HTTP_404_NOT_FOUND)

            # Perbarui stok
            new_stock = inventory.current_stock + quantity

            inventory.current_stock = new_stock
            inventory.last_updated = timezone.localdate()

            inventory.save(update_fields=[
                "current_stock",
                "last_updated",
            ])

            # Perbarui jumlah barang yang sudah diterima
            new_received_quantity = (
                purchase_order.received_quantity + quantity
            )

            purchase_order.received_quantity = new_received_quantity

            # PO selesai hanya jika seluruh pesanan sudah diterima
            is_complete = (
                new_received_quantity == purchase_order.quantity
            )

            if is_complete:
                purchase_order.status = "Received"
                purchase_order.received_date = timezone.localdate()

            purchase_order.save(update_fields=[
                "received_quantity",
                "status",
                "received_date",
            ])

            # Catat transaksi stok masuk
            inventory_transaction = InventoryTransaction.objects.create(
                transaction_id=f"TRX{uuid4().hex[:12].upper()}",
                part=purchase_order.part,
                transaction_date=timezone.localdate(),
                part_name=inventory.part_name or purchase_order.part_name,
                transaction_type="STOCK_IN",
                quantity=quantity,
                unit=inventory.unit,
                reference_type="PURCHASE_ORDER",
                reference_id=purchase_order.po_id,
                balance_after=new_stock,
                unit_cost=purchase_order.unit_cost,
                total_cost=purchase_order.unit_cost * quantity,
                notes=f"Penerimaan barang dari PO {purchase_order.po_id}",
                data_label=purchase_order.data_label,
            )

        return Response({
            "success": True,
            "message": (
                "Seluruh barang berhasil diterima."
                if is_complete
                else "Penerimaan sebagian barang berhasil dicatat."
            ),
            "purchase_order": {
                "po_id": purchase_order.po_id,
                "quantity": purchase_order.quantity,
                "received_quantity": new_received_quantity,
                "remaining_quantity": (
                    purchase_order.quantity - new_received_quantity
                ),
                "status": purchase_order.status,
                "received_date": purchase_order.received_date,
            },
            "inventory": {
                "part_id": purchase_order.part_id,
                "current_stock": new_stock,
            },
            "transaction": InventoryTransactionSerializer(
                inventory_transaction
            ).data,
        }, status=status.HTTP_200_OK)



class PPICRecommendationView(APIView):
    permission_classes = [IsWorkshopStaff]

    def get(self, request):
        recommendations = PPICRecommendation.objects.select_related(
            "part"
        ).order_by("part_id")

        part_id = request.query_params.get("part_id")

        if part_id:
            recommendations = recommendations.filter(
                part_id=part_id
            )

        # Ambil stok dan safety stock aktual
        inventory_by_part = {
            item.part_id: item
            for item in Inventory.objects.all()
        }

        # Hitung sisa PO yang masih berstatus Open
        outstanding_orders = (
            PurchaseOrder.objects
            .filter(status__iexact="Open")
            .values("part_id")
            .annotate(
                outstanding=Sum(
                    F("quantity") - F("received_quantity")
                )
            )
        )

        pending_by_part = {
            item["part_id"]: item["outstanding"] or 0
            for item in outstanding_orders
        }

        data = []

        for recommendation in recommendations:
            part_key = recommendation.part_id
            inventory = inventory_by_part.get(part_key)

            if inventory is None:
                continue

            forecast = recommendation.forecast_demand or 0
            current_stock = inventory.current_stock
            safety_stock = inventory.safety_stock
            pending_po = pending_by_part.get(part_key, 0)

            # Hitung rekomendasi kebutuhan pemesanan
            required_quantity = (
                forecast
                + safety_stock
                - current_stock
                - pending_po
            )

            recommended_quantity = max(
                0,
                ceil(required_quantity),
            )

            # Status rekomendasi dinamis
            if recommended_quantity > 0:
                recommendation_status = "Order Required"
            elif pending_po > 0:
                recommendation_status = "Order Pending"
            else:
                recommendation_status = "Stock Sufficient"

            data.append({
                "recommendation_id": recommendation.recommendation_id,
                "part_id": part_key,
                "part_name": inventory.part_name or recommendation.part_name,
                "brand": inventory.brand or recommendation.brand,
                "model": inventory.model or recommendation.model,
                "vehicle_part": (
                    inventory.vehicle_part
                    or recommendation.vehicle_part
                ),
                "forecast_demand": forecast,
                "current_stock": current_stock,
                "reorder_point": inventory.reorder_point,
                "safety_stock": safety_stock,
                "pending_po_quantity": pending_po,
                "recommended_order_quantity": recommended_quantity,
                "recommendation_status": recommendation_status,
                "priority": recommendation.priority,
                "recommendation_date": recommendation.recommendation_date,
                "data_label": recommendation.data_label,
            })

        return Response({
            "success": True,
            "total": len(data),
            "data": data,
        }, status=status.HTTP_200_OK)


class RepairQueueListView(APIView):
    permission_classes = [IsWorkshopStaff]

    def get(self, request):
        queryset = RepairQueue.objects.select_related(
            "repair_order",
            "service_request",
            "vehicle",
        ).order_by("queue_number", "queue_id")

        queue_status = request.query_params.get("status")

        if queue_status:
            queryset = queryset.filter(
                queue_status__iexact=queue_status
            )

        serializer = RepairQueueSerializer(
            queryset,
            many=True,
        )

        return Response({
            "success": True,
            "total": queryset.count(),
            "data": serializer.data,
        }, status=status.HTTP_200_OK)


class RepairQueueStartView(APIView):
    permission_classes = [IsWorkshopStaff]

    def post(self, request, queue_id):
        with transaction.atomic():
            queue = get_object_or_404(
                RepairQueue.objects.select_for_update().select_related(
                    "repair_order",
                    "service_request",
                ),
                queue_id=queue_id,
            )

            repair_order = RepairOrder.objects.select_for_update().get(
                pk=queue.repair_order_id
            )

            service_request = ServiceRequest.objects.select_for_update().get(
                pk=queue.service_request_id
            )

            if queue.queue_status in ["Completed", "Cancelled"]:
                return Response({
                    "success": False,
                    "message": f"Repair Queue berstatus {queue.queue_status} dan tidak dapat dimulai.",
                }, status=status.HTTP_400_BAD_REQUEST)

            if queue.queue_status == "In Progress":
                return Response({
                    "success": False,
                    "message": "Repair sudah berjalan.",
                }, status=status.HTTP_400_BAD_REQUEST)

            part = repair_order.part
            stock_issued = False

            if part is not None:
                existing_transaction = InventoryTransaction.objects.filter(
                    transaction_type="STOCK_OUT",
                    reference_id=repair_order.repair_order_id,
                ).exists()

                if not existing_transaction:
                    inventory = Inventory.objects.select_for_update().filter(
                        part_id=part.pk
                    ).first()

                    if inventory is None:
                        return Response({
                            "success": False,
                            "message": "Data inventory untuk spare part tidak ditemukan.",
                        }, status=status.HTTP_404_NOT_FOUND)

                    quantity = repair_order.quantity_required

                    if inventory.current_stock < quantity:
                        queue.queue_status = "Waiting"
                        repair_order.status = "Waiting"

                        queue.save(update_fields=["queue_status"])
                        repair_order.save(update_fields=["status"])

                        return Response({
                            "success": False,
                            "message": "Insufficient stock — receive a Purchase Order first.",
                            "current_stock": inventory.current_stock,
                            "requested_quantity": quantity,
                        }, status=status.HTTP_400_BAD_REQUEST)

                    new_stock = inventory.current_stock - quantity

                    inventory.current_stock = new_stock
                    inventory.last_updated = timezone.localdate()
                    inventory.save(update_fields=[
                        "current_stock",
                        "last_updated",
                    ])

                    unit_cost = part.standard_price

                    InventoryTransaction.objects.create(
                        transaction_id=f"TRX{uuid4().hex[:12].upper()}",
                        part=part,
                        transaction_date=timezone.localdate(),
                        part_name=inventory.part_name or part.part_name,
                        transaction_type="STOCK_OUT",
                        quantity=quantity,
                        reference_type="REPAIR_ORDER",
                        unit=inventory.unit,
                        reference_id=repair_order.repair_order_id,
                        balance_after=new_stock,
                        unit_cost=unit_cost,
                        total_cost=unit_cost * quantity,
                        notes="Part issued to repair",
                    )

                stock_issued = True

            queue.queue_status = "In Progress"
            queue.actual_start_date = timezone.localdate()

            repair_order.status = "In Progress"
            service_request.request_status = "In Repair"

            queue.save(update_fields=[
                "queue_status",
                "actual_start_date",
            ])
            repair_order.save(update_fields=["status"])
            service_request.save(update_fields=["request_status"])

        return Response({
            "success": True,
            "message": (
                "Repair started" +
                (" · stock issued" if stock_issued else "")
            ),
            "data": {
                "queue_id": queue.queue_id,
                "queue_status": queue.queue_status,
                "repair_order_id": repair_order.repair_order_id,
                "repair_order_status": repair_order.status,
                "service_request_id": service_request.service_request_id,
                "request_status": service_request.request_status,
                "actual_start_date": queue.actual_start_date,
                "stock_issued": stock_issued,
            },
        }, status=status.HTTP_200_OK)



class RepairQueueCompleteView(APIView):
    permission_classes = [IsWorkshopStaff]

    def post(self, request, queue_id):
        with transaction.atomic():
            queue = get_object_or_404(
                RepairQueue.objects.select_for_update(),
                queue_id=queue_id,
            )

            repair_order = RepairOrder.objects.select_for_update().get(
                pk=queue.repair_order_id
            )

            service_request = ServiceRequest.objects.select_for_update().get(
                pk=queue.service_request_id
            )

            if queue.queue_status in ["Completed", "Cancelled"]:
                return Response({
                    "success": False,
                    "message": (
                        f"Repair Queue berstatus {queue.queue_status} "
                        "dan tidak dapat diselesaikan kembali."
                    ),
                }, status=status.HTTP_400_BAD_REQUEST)

            if queue.queue_status != "In Progress":
                return Response({
                    "success": False,
                    "message": "Repair harus dimulai sebelum diselesaikan.",
                }, status=status.HTTP_400_BAD_REQUEST)

            today = timezone.localdate()

            queue.queue_status = "Completed"
            queue.actual_completion_date = today

            repair_order.status = "Completed"
            repair_order.completed_date = today

            service_request.request_status = "Completed"

            queue.save(update_fields=[
                "queue_status",
                "actual_completion_date",
            ])

            repair_order.save(update_fields=[
                "status",
                "completed_date",
            ])

            service_request.save(update_fields=[
                "request_status",
            ])

        return Response({
            "success": True,
            "message": "Repair completed",
            "data": {
                "queue_id": queue.queue_id,
                "queue_status": queue.queue_status,
                "actual_completion_date": queue.actual_completion_date,
                "repair_order_id": repair_order.repair_order_id,
                "repair_order_status": repair_order.status,
                "completed_date": repair_order.completed_date,
                "service_request_id": service_request.service_request_id,
                "request_status": service_request.request_status,
            },
        }, status=status.HTTP_200_OK)


class ServiceRequestAIAssessmentsView(ServiceRequestPhotosView):
    """
    API untuk membaca seluruh riwayat hasil analisis AI
    dari foto-foto dalam satu service request.
    """

    http_method_names = ["get", "options"]

    def get(self, request, service_request_id):

        # Validasi service request dan hak akses pengguna
        service_request = self.get_service_request(
            request,
            service_request_id,
        )

        # Ambil seluruh riwayat analisis AI
        assessments = (
            AIPhotoAssessment.objects
            .filter(
                photo__service_request=service_request
            )
            .select_related("photo")
            .order_by("-created_at")
        )

        data = [
            {
                "assessment_id": assessment.assessment_id,
                "photo_id": assessment.photo_id,
                "original_filename": (
                    assessment.photo.original_filename
                ),
                "image_width": assessment.image_width,
                "image_height": assessment.image_height,
                "detections": assessment.detections,
                "severity": assessment.severity,
                "description": assessment.description,
                "model_versions": assessment.model_versions,
                "created_at": assessment.created_at,
            }
            for assessment in assessments
        ]

        return Response(
            {
                "success": True,
                "service_request_id": (
                    service_request.service_request_id
                ),
                "total": len(data),
                "assessments": data,
            },
            status=status.HTTP_200_OK,
        )



class ServiceRequestCostEstimateView(ServiceRequestPhotosView):
    """
    API untuk menghitung estimasi biaya kerusakan
    berdasarkan hasil assessment AI dan referensi RepairCost.
    """

    http_method_names = ["get", "options"]


    def get(self, request, service_request_id):
        service_request = self.get_service_request(
            request,
            service_request_id,
        )

        severity_override = request.query_params.get("severity")

        if severity_override:
            # Hanya staf bengkel yang boleh mengubah severity.
            if not (
                request.user.is_staff
                or request.user.is_superuser
            ):
                return Response(
                    {
                        "success": False,
                        "message": (
                            "Hanya staf bengkel yang dapat "
                            "mengubah severity estimasi."
                        ),
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            allowed_severities = {
                "minor": "Minor",
                "moderate": "Moderate",
                "severe": "Severe",
            }

            normalized_severity = str(
                severity_override
            ).strip().lower()

            if normalized_severity not in allowed_severities:
                return Response(
                    {
                        "success": False,
                        "message": (
                            "Severity harus Minor, Moderate, "
                            "atau Severe."
                        ),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            severity_override = allowed_severities[
                normalized_severity
            ]

        result = calculate_service_request_cost(
            service_request,
            severity_override=severity_override,
        )

        return Response(
            {
                "success": True,
                **result,
            },
            status=status.HTTP_200_OK,
        )
