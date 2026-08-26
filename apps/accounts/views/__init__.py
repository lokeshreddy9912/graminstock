"""apps.accounts.views was split into topic modules for readability (each
used to live in one 1700+ line file). This re-exports every public view
function so `from apps.accounts import views as accounts_views` and
`accounts_views.some_view` keep working exactly as before from config/urls.py."""
from .auth import *  # noqa: F401,F403
from .addresses import *  # noqa: F401,F403
from .browse import *  # noqa: F401,F403
from .cart import *  # noqa: F401,F403
from .orders import *  # noqa: F401,F403
from .profile import *  # noqa: F401,F403
from .notifications import *  # noqa: F401,F403
