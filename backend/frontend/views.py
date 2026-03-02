from django.views.generic import TemplateView

class LoginView(TemplateView):
    template_name = 'frontend/login.html'

class DashboardView(TemplateView):
    template_name = 'frontend/dashboard.html'

class WorkspaceView(TemplateView):
    template_name = 'frontend/workspace.html'
