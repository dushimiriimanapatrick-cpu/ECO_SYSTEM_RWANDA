"""Human-readable identifiers (e.g. ZONE-000001, BIN-000042) assigned after insert."""
from django.db import models, transaction


class CodedModel(models.Model):
    CODE_PREFIX = "OBJ"
    code = models.CharField(max_length=40, unique=True, blank=True, null=True, db_index=True)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.code == "":
            self.code = None
        creating = self.pk is None and not self.code
        with transaction.atomic():
            super().save(*args, **kwargs)
            if creating:
                self.code = f"{self.CODE_PREFIX}-{self.pk:06d}"
                type(self).objects.filter(pk=self.pk).update(code=self.code)
