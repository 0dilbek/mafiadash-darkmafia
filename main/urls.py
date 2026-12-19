from django.urls import path
from . import views
from bot import views as bot_views
from bot import shashka_views

urlpatterns = [
    # Landing
    path('', views.landing, name='landing'),

    # Guruh panel (magic-link auth)
    path('auth/login/',  bot_views.magic_login,       name='magic_login'),
    path('auth/error/',  bot_views.magic_login_error, name='magic_login_error'),
    path('group/<uuid:token>/', bot_views.panel_entry,       name='panel_entry'),
    path('group/',              bot_views.group_dashboard,   name='group_dashboard'),
    path('group/roles/',        bot_views.group_role_order,  name='group_role_order'),
    path('group/max-players/',  bot_views.group_max_players, name='group_max_players'),

    # API
    path('api/group-chart/',   bot_views.group_chart_data,   name='group_chart_data'),
    path('api/generate-link/', bot_views.generate_panel_link, name='generate_panel_link'),

    # O'yin statistikasi
    path('gstats/<int:game_id>/', views.game_stats, name='game_stats'),

    # Debug (vaqtinchalik)
    path('api/debug-stats/', views.debug_stats, name='debug_stats'),

    # Shashka mini ilova
    path('shashka/', shashka_views.shashka_page, name='shashka'),
    path('api/shashka/games/', shashka_views.shashka_create, name='shashka_create'),
    path('api/shashka/sync/', shashka_views.shashka_sync, name='shashka_sync'),
    path('api/shashka/games/<str:public_id>/message/', shashka_views.shashka_message, name='shashka_message'),
    path('api/shashka/games/<str:public_id>/accept/', shashka_views.shashka_accept, name='shashka_accept'),
    path('api/shashka/games/<str:public_id>/reject/', shashka_views.shashka_reject, name='shashka_reject'),
    path('api/shashka/games/<str:public_id>/cancel/', shashka_views.shashka_cancel, name='shashka_cancel'),
    path('api/shashka/games/<str:public_id>/ack/', shashka_views.shashka_ack, name='shashka_ack'),
    path('api/shashka/games/<str:public_id>/', shashka_views.shashka_state, name='shashka_state'),
    path('api/shashka/games/<str:public_id>/move/', shashka_views.shashka_move, name='shashka_move'),
    path('api/shashka/games/<str:public_id>/resign/', shashka_views.shashka_resign, name='shashka_resign'),
    path('api/shashka/games/<str:public_id>/draw/', shashka_views.shashka_draw, name='shashka_draw'),
    path('api/shashka/games/<str:public_id>/draw/answer/', shashka_views.shashka_draw_answer, name='shashka_draw_answer'),
]
