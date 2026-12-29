"""Thank-you post editor: stored edited caption on Shift, pic
selection/order on Photo.

Backfill: every existing consented pic on a Signup starts selected
for its thank-you post, in upload order (today's implicit post);
non-consented pics and pics with no Signup start deselected, so the
editor never presents a non-consented pic as postable.
"""
from django.conf import settings
from django.db import migrations, models


def backfill_photo_selection(apps, schema_editor):
    Photo = apps.get_model("shifts", "Photo")
    # No Signup = no thank-you post to be selected for.
    Photo.objects.filter(shift__isnull=True).update(
        selected_for_post=False, post_sort_order=None)
    # Non-consented pics are never selected.
    Photo.objects.filter(consent_confirmed=False).update(
        selected_for_post=False, post_sort_order=None)
    # Consented pics: selected, upload order per Signup.
    counters = {}
    photos = (Photo.objects.filter(
        shift__isnull=False, consent_confirmed=True)
        .order_by("shift_id", "created_at", "id")
        .only("id", "shift_id"))
    batch = []
    for photo in photos.iterator():
        order = counters.get(photo.shift_id, 0)
        counters[photo.shift_id] = order + 1
        photo.selected_for_post = True
        photo.post_sort_order = order
        batch.append(photo)
        if len(batch) >= 500:
            Photo.objects.bulk_update(
                batch, ["selected_for_post", "post_sort_order"])
            batch = []
    if batch:
        Photo.objects.bulk_update(
            batch, ["selected_for_post", "post_sort_order"])


class Migration(migrations.Migration):
    dependencies = [
        ("shifts", "0023_shift_cancel_reason"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(
            model_name="shift", name="thank_you_caption",
            field=models.TextField(blank=True)),
        migrations.AddField(
            model_name="shift", name="thank_you_caption_edited_by",
            field=models.ForeignKey(
                blank=True, null=True,
                on_delete=models.SET_NULL,
                related_name="thank_you_caption_edits",
                to=settings.AUTH_USER_MODEL)),
        migrations.AddField(
            model_name="shift", name="thank_you_caption_edited_at",
            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(
            model_name="shift",
            name="thank_you_caption_auto_snapshot",
            field=models.TextField(blank=True)),
        migrations.AddField(
            model_name="photo", name="selected_for_post",
            field=models.BooleanField(default=True)),
        migrations.AddField(
            model_name="photo", name="post_sort_order",
            field=models.PositiveIntegerField(blank=True, null=True)),
        migrations.RunPython(
            backfill_photo_selection, migrations.RunPython.noop),
    ]
