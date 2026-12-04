from django.contrib import admin

from .models import Ingredient, ShoppingItem

admin.site.register([Ingredient, ShoppingItem])
