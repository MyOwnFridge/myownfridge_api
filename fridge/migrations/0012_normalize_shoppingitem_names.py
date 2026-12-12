from django.db import migrations

from fridge.recipe_parser import normalize


def normalize_names(apps, schema_editor):
    """이미 저장된 장보기 재료 이름도 새로 저장할 때와 같은 표기로 바꾼다 ('계란' -> '달걀')"""
    ShoppingItem = apps.get_model("fridge", "ShoppingItem")
    for item in ShoppingItem.objects.all():
        name = normalize(item.name)
        if name != item.name:
            item.name = name
            item.save(update_fields=["name"])


class Migration(migrations.Migration):
    dependencies = [("fridge", "0011_survey")]

    # 되돌릴 때는 원래 이름을 알 수 없으니 그대로 둔다
    operations = [migrations.RunPython(normalize_names, migrations.RunPython.noop)]
