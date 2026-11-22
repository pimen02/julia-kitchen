# Fixture sintetis — BUKAN dari ROM nyata.
# Meniru layout Android 12+: LocationManagerService di subpackage /location/.
.class public Lcom/android/server/location/LocationManagerService;
.super Ljava/lang/Object;

.method public addTestProvider(Ljava/lang/String;)V
    .locals 3
    invoke-virtual {v0, v1, v2}, Lcom/android/server/location/injector/AppOpsHelper;->noteOp(ILandroid/location/util/identity/CallerIdentity;)Z
    move-result v0
    return-void
.end method

.method public setTestProviderLocation(Ljava/lang/String;Landroid/location/Location;)V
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
