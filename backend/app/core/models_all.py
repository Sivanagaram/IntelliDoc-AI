"""Import every module's ORM models so FK targets resolve in one MetaData."""
from app.modules.audit import models as _audit  # noqa: F401
from app.modules.auth import models as _auth  # noqa: F401
from app.modules.documents import models as _documents  # noqa: F401
from app.modules.extraction import models as _extraction  # noqa: F401
from app.modules.genai import models as _genai  # noqa: F401
from app.modules.jobs import models as _jobs  # noqa: F401
from app.modules.models_registry import models as _models_registry  # noqa: F401
from app.modules.review import models as _review  # noqa: F401
from app.modules.risk import models as _risk  # noqa: F401
from app.modules.search import models as _search  # noqa: F401
from app.modules.users import models as _users  # noqa: F401
