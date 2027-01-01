from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db.models.signals import post_migrate, post_save

from .roles import Role, permissions_for


def connect(app_config):
    post_migrate.connect(sync_role_groups, sender=app_config)
    post_save.connect(sync_user_group, sender=get_user_model())


def sync_role_groups(using, **kwargs):
    for role in Role:
        group, _ = Group.objects.using(using).get_or_create(name=role.label)
        group.permissions.set(
            Permission.objects.using(using).filter(
                content_type__app_label="accounts", codename__in=permissions_for(role)
            )
        )


def sync_user_group(instance, using, raw=False, **kwargs):
    """Put the user in the group for their role, and in no other role's group."""
    if raw:
        return
    role_groups = Group.objects.using(using).filter(name__in=Role.labels)
    current = role_groups.filter(name=Role(instance.role).label)
    instance.groups.remove(*role_groups.exclude(name=Role(instance.role).label))
    instance.groups.add(*current)
