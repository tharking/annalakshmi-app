from django.db import migrations

MENUS = [
    ("Vegetable Biryani", "main", "Fragrant rice with seasonal vegetables and raita."),
    ("Dal Tadka", "main", "Yellow lentils tempered with ghee, garlic and cumin."),
    ("Chole Masala", "main", "Chickpeas simmered in tomato-onion masala."),
    ("Rajma Masala", "main", "Kidney beans in tomato-onion masala."),
    ("Jeera Rice", "bread", "Basmati rice with cumin."),
    ("Whole Wheat Roti", "bread", "Soft hand-rolled rotis."),
    ("Mixed Vegetable Sabzi", "side", "Seasonal vegetables, mild spices."),
    ("Cucumber Raita", "side", "Yogurt, cucumber and roasted cumin."),
    ("Gulab Jamun", "dessert", "Warm milk dumplings in rose syrup."),
    ("Masala Chai", "drink", "Spiced tea with milk."),
    ("Pizza (restaurant order)", "main", "Restaurant pizza order; confirm quantity with organizer."),
    ("Pasta (restaurant order)", "main", "Restaurant pasta order; confirm quantity with organizer."),
]

def seed(apps, schema_editor):
    MenuItem = apps.get_model("shifts", "MenuItem")
    for name, category, desc in MENUS:
        MenuItem.objects.get_or_create(
            name=name, defaults={"category": category, "description": desc})

class Migration(migrations.Migration):
    dependencies = [("shifts", "0005_shift_host_attendees_shift_host_meal_and_more")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
