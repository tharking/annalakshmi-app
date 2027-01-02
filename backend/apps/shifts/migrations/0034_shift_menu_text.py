from django.db import migrations, models


def backfill_menu_text(apps, schema_editor):
    """Menu becomes one text box (Kamal, Jan 1 2027): carry the
    chosen catalog names over so no Signup loses its menu. Only
    menu_mode=in_app rows backfill: stored items on an
    outside_app/unset Signup were hidden, and menu_text is
    Ring 1, so backfilling those would reveal a hidden menu."""
    Shift = apps.get_model("shifts", "Shift")
    shifts = (Shift.objects.filter(menu_mode="in_app", menu_text="")
              .prefetch_related("menu_items"))
    for shift in shifts.iterator(chunk_size=200):
        names = [item.name for item in shift.menu_items.all()]
        if names:
            shift.menu_text = ", ".join(names)
            shift.save(update_fields=["menu_text"])


class Migration(migrations.Migration):

    dependencies = [
        ("shifts", "0033_wrapup_change_requests"),
    ]

    operations = [
        migrations.AddField(
            model_name="shift",
            name="menu_text",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.RunPython(
            backfill_menu_text, migrations.RunPython.noop),
    ]
