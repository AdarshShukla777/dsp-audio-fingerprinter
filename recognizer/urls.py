from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='index'),  # Landing page
    path('visualize/', views.visualize_page, name='visualize_page'),  # Visualization page
    path('recognize/', views.recognize_song, name='recognize'),
    path('add-song/', views.add_song, name='add_song'),
    path('visualize-audio/', views.visualize_audio, name='visualize_audio'),
    path('visualize-db-song/<str:song_id>/', views.visualize_db_song, name='visualize_db_song'),
    path('api/songs/', views.get_song_list, name='get_song_list'),
    path('api/song/<str:song_id>/', views.get_song_detail, name='get_song_detail'),
]