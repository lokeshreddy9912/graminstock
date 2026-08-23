from django.db.models.signals import pre_save
from django.dispatch import receiver
from .models import Shopkeeper


@receiver(pre_save, sender=Shopkeeper)
def notify_on_approval(sender, instance, **kwargs):
    """Fire a notification the moment an admin flips is_approved on."""
    if not instance.pk:
        return  # brand new shopkeeper being created — nothing to compare against

    try:
        previous = Shopkeeper.objects.get(pk=instance.pk)
    except Shopkeeper.DoesNotExist:
        return

    if not previous.is_approved and instance.is_approved:
        from apps.accounts.models import Notification
        Notification.notify_shopkeeper(
            instance, 'account_approved',
            "Account approved!",
            "Your shop has been approved and is now live on GraminStock.",
            context={},
        )