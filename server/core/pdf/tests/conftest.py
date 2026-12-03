import os

import pytest
from django.conf import settings


@pytest.fixture(autouse=True)
def _skip_without_soffice(request):
    """Tests marked ``libreoffice`` skip only when SOFFICE_PATH is missing."""
    if request.node.get_closest_marker("libreoffice"):
        path = getattr(settings, "SOFFICE_PATH", "") or ""
        if not path or not os.path.isfile(path):
            pytest.skip("SOFFICE_PATH is not set to an existing file")
