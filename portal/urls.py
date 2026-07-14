from django.urls import path

from . import views

app_name = 'portal'

urlpatterns = [
    path('', views.login_view, name='login'),
    path('dashboard/', views.dashboard_view, name='dashboard'),
    path('logout/', views.logout_view, name='logout'),
    path('api/login-by-phone/', views.api_login_by_phone, name='api_login_by_phone'),
    path('api/activate/', views.api_activate, name='api_activate'),
    path('api/extend/', views.api_extend, name='api_extend'),
    path('api/change-profile/', views.api_change_profile, name='api_change_profile'),
]
