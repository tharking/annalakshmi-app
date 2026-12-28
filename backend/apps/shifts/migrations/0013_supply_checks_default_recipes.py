from django.db import migrations, models

# Per-batch (serves 50) quantities for the default menu, so the
# supplies checklist can scale to grouped total meals.
RECIPES = {
    "Rajma Masala": (
        "Rajma (kidney beans, dry) 4 kg\n"
        "Onions 5 kg\nTomatoes 6 kg\nGinger-garlic paste 0.5 kg\n"
        "Cooking oil 1 litre\nGaram masala 0.1 kg\nSalt 0.2 kg",
        "Large cooking pot 1\nPressure cooker 1",
    ),
    "Jeera Rice": (
        "Basmati rice 6 kg\nCumin seeds 0.1 kg\nGhee or oil 0.5 litre\n"
        "Salt 0.2 kg",
        "Large rice pot 1",
    ),
    "Mixed Vegetable Sabzi": (
        "Mixed seasonal vegetables 10 kg\nOnions 3 kg\n"
        "Cooking oil 1 litre\nTurmeric 0.1 kg\nSalt 0.2 kg",
        "Large kadai or wok 1",
    ),
    "Dal Tadka": (
        "Yellow lentils (toor/moong) 4 kg\nOnions 3 kg\nTomatoes 4 kg\n"
        "Ghee 0.5 litre\nGarlic 0.3 kg\nSalt 0.2 kg",
        "Large cooking pot 1",
    ),
    "Vegetable Biryani": (
        "Basmati rice 7 kg\nMixed vegetables 8 kg\nOnions 4 kg\n"
        "Yogurt 2 kg\nBiryani masala 0.2 kg\nOil 1 litre\nSalt 0.2 kg",
        "Large biryani pot 1",
    ),
    "Chole Masala": (
        "Chickpeas (dry) 4 kg\nOnions 5 kg\nTomatoes 6 kg\n"
        "Chole masala 0.2 kg\nOil 1 litre\nSalt 0.2 kg",
        "Large cooking pot 1\nPressure cooker 1",
    ),
}


def seed_recipes(apps, schema_editor):
    MenuItem = apps.get_model("shifts", "MenuItem")
    for name, (ingredients, supplies) in RECIPES.items():
        item = MenuItem.objects.filter(name=name, program__isnull=True).first()
        if item is None:
            continue
        # Never overwrite recipe text an organizer already wrote.
        changed = []
        if not item.ingredients:
            item.ingredients = ingredients
            changed.append("ingredients")
        if not item.supplies:
            item.supplies = supplies
            changed.append("supplies")
        if changed:
            item.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [("shifts", "0012_shiftoffer_last_offer_reminder_at")]
    operations = [
        migrations.AddField(
            model_name="shift", name="supply_checks",
            field=models.JSONField(blank=True, default=dict)),
        migrations.RunPython(seed_recipes, migrations.RunPython.noop),
    ]
