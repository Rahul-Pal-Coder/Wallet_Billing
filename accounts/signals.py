"""Signals for provisioning per-user wallets automatically."""

from django.db.models.signals import post_save
from django.dispatch import receiver

from accounts.models import User


@receiver(post_save, sender=User)
def create_wallet_for_user(sender, instance: User, created: bool, **kwargs):
    """Ensure every USER account automatically gets a wallet upon creation."""
    if created and instance.role == User.Role.USER:
        from wallet.models import Wallet

        Wallet.objects.get_or_create(user=instance)
