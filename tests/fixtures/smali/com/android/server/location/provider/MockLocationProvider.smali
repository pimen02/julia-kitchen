# Fixture sintetis — BUKAN dari ROM nyata.
# Meniru layout Android 12+: MockLocationProvider.setProviderLocation()
# mencap lokasi mock dengan setIsFromMockProvider(true).
.class public Lcom/android/server/location/provider/MockLocationProvider;
.super Ljava/lang/Object;

.method public setProviderLocation(Landroid/location/Location;)V
    .locals 2
    new-instance v0, Landroid/location/Location;
    invoke-direct {v0, p1}, Landroid/location/Location;-><init>(Landroid/location/Location;)V
    const/4 v1, 0x1
    invoke-virtual {v0, v1}, Landroid/location/Location;->setIsFromMockProvider(Z)V
    return-void
.end method

.method public clearMock()V
    .locals 0
    return-void
.end method
