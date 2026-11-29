from services.benefits.app.api import coupons, partners, rewards
from shared.app import create_app
from shared.messaging import ConsumerSpec

app = create_app("benefits", routers=[partners.router, rewards.router, coupons.router], consumers=[
    ConsumerSpec("benefits", "rewards.requested", rewards.apply_rewards, transactional=True),
])
