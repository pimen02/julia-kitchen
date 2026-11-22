# Fixture sintetis — BUKAN dari ROM nyata.
# Meniru layout pre-Android 12: flag mock dicap di
# LocationManagerService.handleLocationChanged().
.class public Lcom/android/server/LocationManagerService;
.super Ljava/lang/Object;

.method public handleLocationChanged(Landroid/location/Location;)V
    .locals 2
    const/4 v0, 0x1
    invoke-virtual {p1, v0}, Landroid/location/Location;->setIsFromMockProvider(Z)V
    return-void
.end method

.method public addTestProvider(Ljava/lang/String;)V
    .locals 3
    invoke-virtual {v0, v1, v2}, Lcom/android/server/location/injector/AppOpsHelper;->noteOp(ILandroid/location/util/identity/CallerIdentity;)Z
    move-result v0
    return-void
.end method

.method public canCallerAccessMockLocation()Z
    .locals 1
    const/4 v0, 0x0
    return v0
.end method
