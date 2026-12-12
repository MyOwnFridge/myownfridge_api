from django.db import migrations

# 앱 코드를 빌려 쓴다. 나중에 이 함수를 옮기거나 지우면 이름 정리만 건너뛴다 (새 DB는 장보기 항목이 없어 상관없다)
try:
    from fridge.recipe_parser import normalize
except ImportError:
    normalize = None


def normalize_names(apps, schema_editor):
    """이미 저장된 장보기 재료 이름도 새로 저장할 때와 같은 표기로 바꾼다 ('계란' -> '달걀')"""
    if normalize is None:
        return
    ShoppingItem = apps.get_model("fridge", "ShoppingItem")
    recipe_names = set(apps.get_model("fridge", "RecipeIngredient").objects.values_list("name", flat=True))
    for item in ShoppingItem.objects.all():
        name = normalize(item.name)
        # 새로 저장할 때와 같은 규칙: 레시피 재료에 있는 이름으로만 바꾸고, 빈 이름("." 등)이 되면 그대로 둔다
        if name and name in recipe_names and name != item.name:
            item.name = name
            item.save(update_fields=["name"])


class Migration(migrations.Migration):
    dependencies = [("fridge", "0011_survey")]

    # 되돌릴 때는 원래 이름을 알 수 없으니 그대로 둔다
    operations = [migrations.RunPython(normalize_names, migrations.RunPython.noop)]
