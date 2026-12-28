from django.contrib.staticfiles.apps import StaticFilesConfig


class StaticFiles(StaticFilesConfig):
    """`collectstatic` also copies static/roadstar/.htaccess, which tells browsers to keep the files."""
    ignore_patterns = ['CVS', '.DS_Store', '._*', '.git*', '*~']
