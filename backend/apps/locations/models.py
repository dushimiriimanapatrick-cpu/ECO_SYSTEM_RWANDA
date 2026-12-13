"""Rwanda administrative hierarchy: Province > District > Sector > Cell > Village."""
from django.db import models

from apps.core.models import TimeStampedModel


class AdministrativeArea(TimeStampedModel):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=30, blank=True, help_text="Official administrative code, if known")
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True
        ordering = ["name"]

    def __str__(self):
        return self.name


class Province(AdministrativeArea):
    class Meta(AdministrativeArea.Meta):
        constraints = [models.UniqueConstraint(fields=["name"], name="uniq_province_name")]


class District(AdministrativeArea):
    province = models.ForeignKey(Province, on_delete=models.PROTECT, related_name="districts")

    class Meta(AdministrativeArea.Meta):
        constraints = [models.UniqueConstraint(fields=["province", "name"], name="uniq_district_in_province")]


class Sector(AdministrativeArea):
    district = models.ForeignKey(District, on_delete=models.PROTECT, related_name="sectors")

    class Meta(AdministrativeArea.Meta):
        constraints = [models.UniqueConstraint(fields=["district", "name"], name="uniq_sector_in_district")]


class Cell(AdministrativeArea):
    sector = models.ForeignKey(Sector, on_delete=models.PROTECT, related_name="cells")

    class Meta(AdministrativeArea.Meta):
        constraints = [models.UniqueConstraint(fields=["sector", "name"], name="uniq_cell_in_sector")]


class Village(AdministrativeArea):
    cell = models.ForeignKey(Cell, on_delete=models.PROTECT, related_name="villages")

    class Meta(AdministrativeArea.Meta):
        constraints = [models.UniqueConstraint(fields=["cell", "name"], name="uniq_village_in_cell")]

    @property
    def full_path(self):
        cell = self.cell
        sector = cell.sector
        district = sector.district
        return f"{district.province.name} / {district.name} / {sector.name} / {cell.name} / {self.name}"
