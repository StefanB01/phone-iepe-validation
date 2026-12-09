$ErrorActionPreference = "Stop"

$Sdk = Join-Path $env:LOCALAPPDATA "Android\Sdk"
$BuildTools = Join-Path $Sdk "build-tools\36.1.0"
$AndroidJar = Join-Path $Sdk "platforms\android-36.1\android.jar"
$JavaHome = "C:\Program Files\Android\Android Studio\jbr"
$env:JAVA_HOME = $JavaHome
$Root = $PSScriptRoot
$Output = Join-Path $Root "build\manual"
$Classes = Join-Path $Output "classes"
$Dex = Join-Path $Output "dex"

New-Item -ItemType Directory -Force $Classes, $Dex | Out-Null

& "$JavaHome\bin\javac.exe" -encoding UTF-8 -source 17 -target 17 `
    -cp $AndroidJar -d $Classes `
    "$Root\app\src\main\java\ro\catmaneasy\sensor\MainActivity.java"
if ($LASTEXITCODE) { throw "javac failed" }

& "$BuildTools\aapt2.exe" link `
    --manifest "$Root\app\src\main\AndroidManifest.xml" `
    -I $AndroidJar -o "$Output\base-unsigned.apk" `
    --min-sdk-version 26 --target-sdk-version 36 `
    --version-code 1 --version-name 1.0
if ($LASTEXITCODE) { throw "aapt2 failed" }

$ClassFiles = Get-ChildItem $Classes -Recurse -Filter *.class |
    Select-Object -ExpandProperty FullName
& "$BuildTools\d8.bat" --lib $AndroidJar --min-api 26 --output $Dex $ClassFiles
if ($LASTEXITCODE) { throw "d8 failed" }

& "$JavaHome\bin\jar.exe" uf "$Output\base-unsigned.apk" -C $Dex classes.dex
if ($LASTEXITCODE) { throw "jar update failed" }
& "$BuildTools\zipalign.exe" -p -f 4 `
    "$Output\base-unsigned.apk" "$Output\aligned.apk"
if ($LASTEXITCODE) { throw "zipalign failed" }

$KeyStore = Join-Path $env:USERPROFILE ".android\debug.keystore"
if (-not (Test-Path $KeyStore)) {
    New-Item -ItemType Directory -Force (Split-Path $KeyStore) | Out-Null
    & "$JavaHome\bin\keytool.exe" -genkeypair -keystore $KeyStore `
        -storepass android -alias androiddebugkey -keypass android `
        -dname "CN=Android Debug,O=Android,C=US" -keyalg RSA `
        -keysize 2048 -validity 10000
}

$Apk = Join-Path $Output "catman-accelerometer-debug.apk"
& "$BuildTools\apksigner.bat" sign --ks $KeyStore `
    --ks-pass pass:android --key-pass pass:android `
    --out $Apk "$Output\aligned.apk"
if ($LASTEXITCODE) { throw "apksigner failed" }
& "$BuildTools\apksigner.bat" verify --verbose $Apk
if ($LASTEXITCODE) { throw "APK verification failed" }

Write-Host "APK created: $Apk"
