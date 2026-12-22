from rest_framework import serializers

from .models import ImportBatch, ImportRecord


class ImportRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImportRecord
        fields = ["id", "row_number", "raw_data", "service_date", "shelter_name",
                  "family_name", "status", "matched_family", "matched_shelter",
                  "message", "created_at"]
        read_only_fields = fields


class ImportBatchListSerializer(serializers.ModelSerializer):
    """Recent-imports list row: counts only, no per-row records."""

    class Meta:
        model = ImportBatch
        fields = ["id", "filename", "status", "total_rows",
                  "matched_rows", "duplicate_rows", "conflict_rows",
                  "imported_rows", "created_at"]
        read_only_fields = fields


class ImportBatchSerializer(serializers.ModelSerializer):
    records = ImportRecordSerializer(many=True, read_only=True)

    class Meta:
        model = ImportBatch
        fields = ["id", "uploaded_by", "program", "filename", "status", "total_rows",
                  "matched_rows", "duplicate_rows", "conflict_rows", "imported_rows",
                  "notes", "records", "created_at", "updated_at"]
        read_only_fields = fields
