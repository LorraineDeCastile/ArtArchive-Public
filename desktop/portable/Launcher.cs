using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

// Which disk holds the program, from facts alone, so the rules can be tested without a computer of each kind
// (LauncherTest.cs). The system disk holds the program only on a computer that has no other local disk at
// all, and only after its owner agreed once on that computer.
static class DiskRules {
    internal const long SystemFirst=2L*1024*1024*1024, SystemAgain=512L*1024*1024;

    // The order in which the disks with room are tried: the owner's choice, the one used before, the roomiest.
    internal static string[] Order(string[] usable,string preferred,string previous) {
        return new[]{preferred,previous}.Concat(usable).Distinct().Where(usable.Contains).ToArray();
    }

    // "none": this computer has another local disk, so never. "full": too little room. "ask": not agreed yet. "use".
    internal static string SystemDisk(bool otherDisks,bool agreed,long free) {
        if(otherDisks) return "none";
        if(free<(agreed ? SystemAgain : SystemFirst)) return "full";
        return agreed ? "use" : "ask";
    }
}

static class Layout {
    // The archive's folders under today's names, then under the names they had before the six folders: a
    // launcher of this version opens the archive before and after it is rearranged.
    internal static readonly string[] Software={"05_软件程序","08_软件程序"}, Roles={"01_角色创作档案","04_角色创作档案"};

    internal static string First(string root,string[] names,string below,Func<string,bool> exists) {
        foreach(var name in names)
            if(exists(below==null ? Path.Combine(root,name) : Path.Combine(root,name,below))) return name;
        return null;
    }
}

class Portable {
    const string Relative = @"ArtArchiveData\ArtArchive";
    const string Components = "程序运行组件", Versions = "历史软件版本";
    const string Library = "2e3bf3b1-1d74-476c-9e26-3f2552f325b1";
    static readonly string Self = Assembly.GetExecutingAssembly().Location;
#if PREVIEW
    // The preview channel: its own pCloud folder, pointer, signing identity, launcher folder and runtime folder.
    // It never reads or writes the release pointer, the release launcher or the release runtime.
    const string Channel = "预览版", Pointer = "preview.txt", Product = "ArtArchive Preview";
    // One folder per computer for everything large: <data disk>:\ArtArchive (see desktop/workspace.py).
    const string RuntimeFolder = @"ArtArchive\Preview", KeyResource = "PreviewPublicKey";
    const string PayloadDomain = "ArtArchive preview v1\n", LauncherDomain = "ArtArchive preview launcher v1\n";
    const string NamePattern = @"\A[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,9}\z";
    static readonly string Local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ArtArchive","PreviewLauncher");
#else
    const string RuntimeFolder = "ArtArchive-Public-Runtime", KeyResource = "PortablePublicKey", PayloadDomain = "";
    const string NamePattern = @"\A[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}\z";
    static readonly string Local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ArtArchive-Public","Launcher");
#endif

    static string Software(string root) {
        return Layout.First(root,Layout.Software,Path.Combine(Components,"library.id"),File.Exists);
    }

    static bool Matches(string root) {
        try {
            var software=Software(root);
            return software!=null && Layout.First(root,Layout.Roles,null,Directory.Exists)!=null
                && File.ReadAllText(Path.Combine(root,software,Components,"library.id")).Trim()==Library
                && string.Equals(new DriveInfo(Path.GetPathRoot(root)).VolumeLabel,"pCloud Drive",StringComparison.OrdinalIgnoreCase);
        } catch (IOException) {return false;} catch (UnauthorizedAccessException) {return false;}
    }

    static string FindRoot() {
        string adjacent=Path.Combine(Path.GetPathRoot(Self),Relative);
        if(Matches(adjacent)) return adjacent;
        foreach(var drive in DriveInfo.GetDrives()) {
            if(drive.DriveType==DriveType.CDRom) continue;
            var root=Path.Combine(drive.RootDirectory.FullName,Relative);
            if(Matches(root)) return root;
        }
        return null;
    }

    static string Hash(string file) {
        using(var input=File.OpenRead(file)) using(var hash=SHA256.Create())
            return BitConverter.ToString(hash.ComputeHash(input)).Replace("-","").ToLowerInvariant();
    }

    static bool VersionName(string v) {return Regex.IsMatch(v,NamePattern);}

    static string LocalDirectory(string path) {
        Directory.CreateDirectory(path);
        if((File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)
            throw new IOException("运行目录不可为链接");
        return path;
    }

    static readonly string PreferredDrive=Path.Combine(Local,"runtime-drive.txt");
    static readonly string AutoDrive=Path.Combine(Local,"runtime-auto-drive.txt");

    static string ReadDrive(string path) {
        try {
            if(!File.Exists(path) || (File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0) return "";
            string value=File.ReadAllText(path).Trim();
            return Regex.IsMatch(value,@"\A[A-Za-z]:\\\z") ? value.ToUpperInvariant() : "";
        } catch(IOException) {return "";}
          catch(UnauthorizedAccessException) {return "";}
    }

    static void SaveDrive(string path,string value) {
        if(ReadDrive(path)==value) return;
        LocalDirectory(Local);
        string tmp=Path.Combine(Local,Guid.NewGuid().ToString("N")+".tmp");
        try {
            File.WriteAllText(tmp,value,Encoding.ASCII);
            if(File.Exists(path)) File.Replace(tmp,path,null);
            else File.Move(tmp,path);
        } finally {if(File.Exists(tmp)) File.Delete(tmp);}
    }

    // A local fixed NTFS disk: not the archive's own volume, a pCloud volume, a network or a removable drive.
    static bool LocalDisk(DriveInfo drive,string archive) {
        try {
            return !(archive!=null && string.Equals(Path.GetPathRoot(archive),drive.Name,StringComparison.OrdinalIgnoreCase))
                && drive.IsReady && drive.DriveType==DriveType.Fixed
                && string.Equals(drive.DriveFormat,"NTFS",StringComparison.OrdinalIgnoreCase)
                && !string.Equals(drive.VolumeLabel,"pCloud Drive",StringComparison.OrdinalIgnoreCase);
        } catch(IOException) {return false;}
          catch(UnauthorizedAccessException) {return false;}
    }

    static long FreeBytes(DriveInfo drive,string archive) {
        try { return LocalDisk(drive,archive) ? drive.AvailableFreeSpace : 0; }
        catch(IOException) {return 0;}
        catch(UnauthorizedAccessException) {return 0;}
    }

    static string[] EligibleDrives(string archive) {
        return DriveInfo.GetDrives().Select(drive=>new {drive.Name, Free=FreeBytes(drive,archive)})
            .Where(drive=>drive.Free>=1024L*1024*1024)
            .OrderBy(drive=>string.Equals(drive.Name,Path.GetPathRoot(Local),StringComparison.OrdinalIgnoreCase))
            .ThenByDescending(drive=>drive.Free).Select(drive=>drive.Name.ToUpperInvariant()).ToArray();
    }

    static string PrivateRuntime(string drive) {
        if(string.Equals(drive,Path.GetPathRoot(Local),StringComparison.OrdinalIgnoreCase)) return Local;
        using(var identity=WindowsIdentity.GetCurrent()) {
            var user=identity.User;
            string path=Path.Combine(drive,RuntimeFolder,user.Value);
            LocalDirectory(Path.GetDirectoryName(path));
            if(!Directory.Exists(path)) {
                var acl=new DirectorySecurity();
                acl.SetOwner(user);
                acl.SetAccessRuleProtection(true,false);
                acl.AddAccessRule(new FileSystemAccessRule(user,FileSystemRights.FullControl,
                    InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
                Directory.CreateDirectory(path,acl);
            }
            LocalDirectory(path);
            var actual=Directory.GetAccessControl(path);
            if(!user.Equals(actual.GetOwner(typeof(SecurityIdentifier))) || !actual.AreAccessRulesProtected ||
               actual.GetAccessRules(true,true,typeof(SecurityIdentifier)).Cast<FileSystemAccessRule>()
                     .Any(rule=>!user.Equals(rule.IdentityReference)))
                throw new IOException("本机运行目录权限未经确认");
            return path;
        }
    }

    // The owner's agreement to the system disk is remembered beside the launcher (see DiskRules).
    static readonly string SystemConsent=Path.Combine(Local,"system-disk.txt");

    static string Amount(long bytes) {return (bytes/1073741824.0).ToString("0.0")+" GiB";}

    // Program files, caches and temporary files go to the roomiest local fixed disk other than the system
    // disk, chosen once and remembered. Nothing moves to the system disk while such a disk exists.
    static string RuntimeRoot(string archive,bool quiet) {
        var drives=EligibleDrives(archive).Where(d=>d!=SystemDrive).ToArray();
        string preferred=ReadDrive(PreferredDrive), previous=ReadDrive(AutoDrive);
        if(string.Equals(previous,Path.GetPathRoot(Local),StringComparison.OrdinalIgnoreCase)) previous="";
        foreach(var drive in DiskRules.Order(drives,preferred,previous)) {
            string path;
            try { path=PrivateRuntime(drive); }
            catch(IOException) {continue;}
            catch(UnauthorizedAccessException) {continue;}
            try { if(drive!=preferred) SaveDrive(AutoDrive,drive); }
            catch(IOException) {} catch(UnauthorizedAccessException) {}
            return path;
        }
        string name=SystemDrive.TrimEnd('\\');
        bool others=DriveInfo.GetDrives().Any(d=>d.Name.ToUpperInvariant()!=SystemDrive && LocalDisk(d,archive));
        bool agreed=ReadDrive(SystemConsent)==SystemDrive;
        long free=0;
        try {free=new DriveInfo(SystemDrive).AvailableFreeSpace;}
        catch(IOException) {} catch(UnauthorizedAccessException) {}
        switch(DiskRules.SystemDisk(others,agreed,free)) {
            case "none":
                throw new IOException("这台电脑的本机非系统磁盘可用空间不足 1 GiB，或无法写入。已停止，不会改用系统盘（"+name+"）。请清理该磁盘后重新打开。");
            case "full":
                throw new IOException("这台电脑只有系统盘 "+name+"，现在只剩 "+Amount(free)+"。ArtArchive 至少需要 "
                    +Amount(agreed ? DiskRules.SystemAgain : DiskRules.SystemFirst)+" 才能运行，请清出一些空间后重新打开。");
            case "ask":
                if(quiet) throw new IOException("这台电脑只有系统盘 "+name+"，需要本人确认一次才能使用。请直接打开 ArtArchive。");
                string gone=preferred!="" ? preferred : previous;
                if(MessageBox.Show((gone!="" ? "之前使用的 "+gone.TrimEnd('\\')+" 现在找不到。" : "")
                        +"这台电脑没有其他本机磁盘，只有系统盘 "+name+"（可用 "+Amount(free)+"）。\n\n"
                        +"允许 ArtArchive 把程序和缓存放在 "+name+" 吗？\n\n"
                        +"· 以轻量模式运行：不会自己成批读取大型 PSD 和原始作品。\n"
                        +"· 本机缓存有容量上限（默认 64 MiB，可在「设置」中调整），程序只保留当前版本。\n"
                        +"· 只需确认这一次，这台电脑会记住；其他电脑的设置不受影响。",
                        "ArtArchive",MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes)
                    throw new IOException("没有确认使用系统盘，已停止。下次打开时可以重新选择。");
                // An answer that cannot be written is asked for again next time; this start goes on.
                try {SaveDrive(SystemConsent,SystemDrive);Log("system disk agreed "+name);}
                catch(IOException) {} catch(UnauthorizedAccessException) {}
                break;
        }
        return LocalDirectory(Local);
    }

    static bool OnSystemDisk(string path) {
        return string.Equals(Path.GetPathRoot(path),SystemDrive,StringComparison.OrdinalIgnoreCase);
    }

    static void SelectStorage(string archive) {
        const string automatic="自动选择本机磁盘";
        using(var form=new Form()) {
            form.Text="ArtArchive · 本机运行和缓存位置";form.Width=440;form.Height=160;
            var box=new ComboBox {Dock=DockStyle.Top,DropDownStyle=ComboBoxStyle.DropDownList};
            var drives=EligibleDrives(archive).Where(d=>d!=SystemDrive).ToArray();
#if !PREVIEW
            if(drives.Length==0) {
                MessageBox.Show("这台电脑没有可用的本机非系统磁盘，ArtArchive 使用系统盘（"+SystemDrive.TrimEnd('\\')
                    +"）。新增本机磁盘后，可以在这里改选。","ArtArchive");
                return;
            }
#endif
            box.Items.Add(automatic);
            box.Items.AddRange(drives);
            box.SelectedItem=ReadDrive(PreferredDrive);
            if(box.SelectedIndex<0) box.SelectedIndex=0;
            var ok=new Button {Text="保存，下次启动时生效",Dock=DockStyle.Bottom,DialogResult=DialogResult.OK};
            form.Controls.Add(box);form.Controls.Add(ok);form.AcceptButton=ok;
            if(form.ShowDialog()!=DialogResult.OK) return;
#if PREVIEW
            if(box.SelectedIndex==0) {SaveDrive(PreferredDrive,"");SaveDrive(AutoDrive,"");}
#else
            if(box.SelectedIndex==0) SaveDrive(PreferredDrive,"");
#endif
            else {
                string drive=(string)box.SelectedItem;
                PrivateRuntime(drive);
                SaveDrive(PreferredDrive,drive);
            }
        }
    }

    static string VerifiedHash(string dir,string version,out long size) {
        if(!VersionName(version)) throw new InvalidDataException("版本号无效");
        return Manifest(Path.Combine(dir,"release.info"),version,PayloadDomain,160L*1024*1024,out size);
    }

    static string Manifest(string file,string first,string domain,long limit,out long size) {
        var lines=File.ReadAllLines(file);
        if(lines.Length!=4 || lines[0]!=first || !long.TryParse(lines[1],out size) || size<1 || size>limit
            || !Regex.IsMatch(lines[2],@"\A[a-f0-9]{64}\z")) throw new InvalidDataException("发布清单无效");
        using(var key=new RSACryptoServiceProvider()) using(var reader=new StreamReader(
            Assembly.GetExecutingAssembly().GetManifestResourceStream(KeyResource))) {
            key.PersistKeyInCsp=false;
            key.FromXmlString(reader.ReadToEnd());
            if(!key.VerifyData(Encoding.ASCII.GetBytes(domain+string.Join("\n",lines.Take(3))+"\n"),"SHA256",Convert.FromBase64String(lines[3])))
                throw new InvalidDataException("版本签名无效，请等待云盘同步完成后重试");
        }
        return lines[2];
    }

    static string Cache(string software,string version,string runtimeRoot) {
        if(!VersionName(version)) throw new InvalidDataException("版本号无效");
#if PREVIEW
        string folder=Path.Combine(software,version);
#else
        string folder=Path.Combine(software,Versions,version);
#endif
        long size;
        string expected=VerifiedHash(folder,version,out size);
        string components=LocalDirectory(Path.Combine(LocalDirectory(runtimeRoot),"components"));
        string cache=LocalDirectory(Path.Combine(LocalDirectory(Path.Combine(components,version)),expected));
        string app=Path.Combine(cache,"ArtArchive.exe");
        if(File.Exists(app) && (File.GetAttributes(app)&FileAttributes.ReparsePoint)!=0)
            throw new IOException("缓存程序不可为链接");
#if PREVIEW
        // The marker fixes the program to the preview profile; without it the program must not start from here.
        File.WriteAllText(Path.Combine(cache,"preview.json"),"{\"build\":\""+version+"\"}\n",Encoding.ASCII);
#endif
        if(File.Exists(app) && new FileInfo(app).Length==size && Hash(app)==expected) return app;
        string temp=Path.Combine(cache,Guid.NewGuid().ToString("N")+".tmp");
        try {
            File.Copy(Path.Combine(folder,"ArtArchive.exe"),temp,false);
            if(new FileInfo(temp).Length!=size || Hash(temp)!=expected) throw new InvalidDataException("程序组件校验不符，请等待云盘同步完成");
            // Opened twice in a row, two launchers copy at once: the one that finishes second finds the program
            // already there and running. The same verified file is used as it is, not replaced.
            if(File.Exists(app) && new FileInfo(app).Length==size && Hash(app)==expected) return app;
            if(File.Exists(app)) {
                try {File.Replace(temp,app,null);}
                catch(IOException) {if(Hash(app)!=expected) throw;}
                catch(UnauthorizedAccessException) {if(Hash(app)!=expected) throw;}
            }
            else {try {File.Move(temp,app);} catch(IOException) {if(!File.Exists(app)||Hash(app)!=expected) throw;}}
        } finally {if(File.Exists(temp)) File.Delete(temp);}
        return app;
    }

    static void TrimComponents(string runtimeRoot,string active,int retain) {
        try {
            if((File.GetAttributes(runtimeRoot)&FileAttributes.ReparsePoint)!=0) return;
            string components=Path.Combine(runtimeRoot,"components");
            if(!Directory.Exists(components) || (File.GetAttributes(components)&FileAttributes.ReparsePoint)!=0) return;
            var folders=Directory.GetDirectories(components)
                .Where(path=>VersionName(Path.GetFileName(path)) && (File.GetAttributes(path)&FileAttributes.ReparsePoint)==0)
                .OrderByDescending(path=>Path.GetFileName(path)==active)
                .ThenByDescending(path=>new Version(Path.GetFileName(path))).ToArray();
            // Version folders are only ever created by this launcher; "active" is kept, older ones go.
            foreach(var folder in folders.Skip(retain)) {
                foreach(var cache in Directory.GetDirectories(folder)) {
                    string digest=Path.GetFileName(cache), app=Path.Combine(cache,"ArtArchive.exe");
                    if(!Regex.IsMatch(digest,@"\A[a-f0-9]{64}\z") ||
                       (File.GetAttributes(cache)&FileAttributes.ReparsePoint)!=0) continue;
                    string marker=Path.Combine(cache,"preview.json");
                    bool marked=File.Exists(marker) && (File.GetAttributes(marker)&FileAttributes.ReparsePoint)==0;
                    if(Directory.GetFileSystemEntries(cache).Length!=(marked ? 2 : 1) || !File.Exists(app) ||
                       (File.GetAttributes(app)&FileAttributes.ReparsePoint)!=0 || Hash(app)!=digest) continue;
                    try {if(marked) File.Delete(marker);File.Delete(app);Directory.Delete(cache);} catch(IOException) {} catch(UnauthorizedAccessException) {}
                }
                if(Directory.GetFileSystemEntries(folder).Length==0) Directory.Delete(folder);
            }
        } catch(IOException) {} catch(UnauthorizedAccessException) {}
    }

#if !PREVIEW
    static void Shortcut(string software) {
        Directory.CreateDirectory(Local);
        string bootstrap=Path.Combine(Local,"ArtArchive.exe");
        string source=Path.Combine(software,"ArtArchive.exe");
        if(!File.Exists(bootstrap)||Hash(bootstrap)!=Hash(source)) {
            string tmp=Path.Combine(Local,Guid.NewGuid().ToString("N")+".tmp");
            try {
                File.Copy(source,tmp);
                if(File.Exists(bootstrap)) File.Replace(tmp,bootstrap,null); else File.Move(tmp,bootstrap);
            } finally {if(File.Exists(tmp)) File.Delete(tmp);}
        }
        string dest=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),"ArtArchive.lnk");
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link=shell.CreateShortcut(dest);
        if(File.Exists(dest) && !string.Equals((string)link.TargetPath,bootstrap,StringComparison.OrdinalIgnoreCase))
            throw new IOException("桌面已有其他目标的同名快捷方式，请先将它重命名。");
        link.TargetPath=bootstrap;link.Arguments="";link.WorkingDirectory=Environment.SystemDirectory;link.IconLocation=bootstrap+",0";
        link.Description="打开当前 pCloud 版本的 ArtArchive";link.Save();
    }

    static void Switch(string software,string runtimeRoot) {
        string pointer=Path.Combine(software,Components,"current.txt");
        string current=File.ReadAllText(pointer).Trim();
        using(var form=new Form()) {
            form.Text="选择共享软件版本";form.Width=430;form.Height=160;
            var box=new ComboBox {Dock=DockStyle.Top,DropDownStyle=ComboBoxStyle.DropDownList};
            foreach(var folder in Directory.GetDirectories(Path.Combine(software,Versions))) {
                string v=Path.GetFileName(folder);
                if(VersionName(v) && File.Exists(Path.Combine(folder,"release.info"))) box.Items.Add(v);
            }
            box.SelectedItem=current;
            var ok=new Button {Text="切换所有设备下次启动的版本",Dock=DockStyle.Bottom,DialogResult=DialogResult.OK};
            form.Controls.Add(box);form.Controls.Add(ok);form.AcceptButton=ok;
            if(form.ShowDialog()!=DialogResult.OK||box.SelectedItem==null) return;
            string chosen=(string)box.SelectedItem;
            if(chosen==current) return;
            Cache(software,chosen,runtimeRoot);
            if(MessageBox.Show("现用 "+current+"，切换至 "+chosen+"？其他电脑下次启动且云盘同步后生效。","ArtArchive",MessageBoxButtons.YesNo)!=DialogResult.Yes) return;
            string temp=pointer+"."+Guid.NewGuid().ToString("N")+".tmp";
            try {
                File.WriteAllText(temp,chosen+"\n",Encoding.ASCII);
                if(!MoveFileEx(temp,pointer,9)) throw new IOException("版本切换未完成："+System.Runtime.InteropServices.Marshal.GetLastWin32Error());
            } finally {if(File.Exists(temp)) File.Delete(temp);}
        }
    }

    [System.Runtime.InteropServices.DllImport("kernel32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode,SetLastError=true)]
    static extern bool MoveFileEx(string from,string to,int flags);
#endif

    static ProcessStartInfo PrepareStart(string app,string root,string version,string runtime) {
        Directory.CreateDirectory(runtime);
        var start=new ProcessStartInfo(app){UseShellExecute=false,WorkingDirectory=runtime};
        // The one-file client extracts its runtime before the Python application starts.
        start.EnvironmentVariables["TEMP"]=runtime;
        start.EnvironmentVariables["TMP"]=runtime;
        if(root==null) start.EnvironmentVariables.Remove("ARTARCHIVE_DRIVE_ROOT");
        else start.EnvironmentVariables["ARTARCHIVE_DRIVE_ROOT"]=root;
        start.EnvironmentVariables["ARTARCHIVE_PORTABLE_VERSION"]=version;
        return start;
    }

    static void Log(string text) {
        try {
            Directory.CreateDirectory(Local);
            var path=Path.Combine(Local,"startup.log");
            if(File.Exists(path)&&new FileInfo(path).Length>131072) File.WriteAllText(path,"");
            File.AppendAllText(path,DateTimeOffset.Now.ToString("o")+" "+text+Environment.NewLine);
        } catch(IOException) {} catch(UnauthorizedAccessException) {}
    }

    static readonly string SystemDrive=Path.GetPathRoot(Environment.SystemDirectory).ToUpperInvariant();

#if PREVIEW

    // Large files never go to the system disk: the program cache, the one-file extraction and the synthetic
    // archive all live under the runtime chosen here. With too little room the launcher stops and says so.
    static string PreviewRuntime(string archive,string version,string expected,long size) {
        long first=3*size+2L*1024*1024*1024, again=512L*1024*1024;
        string preferred=ReadDrive(PreferredDrive), previous=ReadDrive(AutoDrive);
        var free=DriveInfo.GetDrives().ToDictionary(d=>d.Name.ToUpperInvariant(),d=>FreeBytes(d,archive));
        var drives=free.Where(d=>d.Value>0 && d.Key!=SystemDrive && d.Key!=Path.GetPathRoot(Local).ToUpperInvariant())
            .OrderByDescending(d=>d.Value).Select(d=>d.Key).ToArray();
        // A computer keeps the disk it started with: nothing is moved or fetched again unless the owner changes it.
        string kept=preferred!="" ? preferred : previous;
        if(kept!="") {
            if(!drives.Contains(kept)) throw new IOException("这台电脑之前使用 "+kept+" 存放预览版文件，但现在找不到这个磁盘。请接回磁盘，或运行「更换磁盘」重新选择。");
            drives=new[]{kept};
        }
        foreach(var drive in drives) {
            string app=Path.Combine(drive,RuntimeFolder,WindowsIdentity.GetCurrent().User.Value,"components",version,expected,"ArtArchive.exe");
            if(free[drive] < (File.Exists(app) ? again : first)) continue;
            string path;
            try { path=PrivateRuntime(drive); }
            catch(IOException) {continue;}
            catch(UnauthorizedAccessException) {continue;}
            try { if(drive!=preferred) SaveDrive(AutoDrive,drive); }
            catch(IOException) {} catch(UnauthorizedAccessException) {}
            return path;
        }
        if(kept!="") throw new IOException(kept+" 剩余空间不足，已停止，不会改用其他磁盘或系统盘。请清理后重试，或运行「更换磁盘」。");
        throw new IOException("预览版需要一个非系统盘来存放运行文件和缓存，至少要有 "+Math.Ceiling(first/1073741824.0)
            +" GiB 可用空间。目前没有符合条件的磁盘，已停止，不会改用系统盘（"+SystemDrive.TrimEnd('\\')+"）。");
    }

    // Leftovers of a crashed one-file extraction are regenerable; remove them only while no preview is open.
    static void SweepRuntime(string runtimeRoot) {
        try {
            string lockFile=Path.Combine(runtimeRoot,"preview","instance.lock"), runtime=Path.Combine(runtimeRoot,"runtime");
            if(!Directory.Exists(runtime)) return;
            FileStream held=null;
            try {
                if(File.Exists(lockFile)) held=new FileStream(lockFile,FileMode.Open,FileAccess.ReadWrite,FileShare.None);
                foreach(var folder in Directory.GetDirectories(runtime,"_MEI*"))
                    if((File.GetAttributes(folder)&FileAttributes.ReparsePoint)==0) Directory.Delete(folder,true);
            } finally {if(held!=null) held.Dispose();}
        } catch(IOException) {} catch(UnauthorizedAccessException) {}
    }

    // The preview launcher runs in place from pCloud. It never copies itself, never creates shortcuts and
    // never registers anything with Windows: the only program file it writes is the verified ArtArchive
    // package, into the ArtArchive folder on the data disk. This computer remembers the identity of the
    // publishing computer (the fingerprint of the public key built into the launcher); when a launcher with
    // another identity appears in pCloud, the owner is asked before anything from it is used.
    static string Identity() {
        using(var reader=new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream(KeyResource)))
        using(var sha=SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(Encoding.ASCII.GetBytes(reader.ReadToEnd().Trim()))).Replace("-","").ToLowerInvariant();
    }
    static void Trust(string channel,bool quiet) {
        string note=Path.Combine(Local,"trusted-publisher.txt"), mine=Identity(), known="";
        try {if(File.Exists(note)) known=File.ReadAllText(note).Trim();} catch(IOException) {}
        if(known==mine) return;
        if(known!="") {
            if(quiet) throw new InvalidDataException("预览版的发布电脑已更换，需要本人确认。");
            string who="";
            try {
                var match=Regex.Match(File.ReadAllText(Path.Combine(channel,"publisher.json")),"\"computer\"\\s*:\\s*\"([^\"\\\\]{1,60})\"");
                if(match.Success) who="（pCloud 记录的发布电脑："+match.Groups[1].Value+"）";
            } catch(IOException) {}
            if(MessageBox.Show("预览版的发布电脑已更换"+who+"。\n\n如果这是你本人刚刚在另一台电脑上接管发布，选择「是」继续。\n如果你没有更换过发布电脑，选择「否」，并检查 pCloud 账户安全。",
                    Product,MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)
                throw new InvalidDataException("没有确认新的发布电脑，已停止。");
        }
        LocalDirectory(Local);
        File.WriteAllText(note,mine);
        Log("trusted publisher "+mine.Substring(0,12));
    }

    [STAThread] static int Main(string[] args) {
        bool quiet=args.Contains("--quiet");
        if(quiet) args=args.Where(value=>value!="--quiet").ToArray();
        string stage="locate-drive";
        try {
            bool localBundle=Path.GetFileNameWithoutExtension(Self)==Product+" Local";
            string root=FindRoot();
            if(args.SequenceEqual(new[]{"--storage"})) {stage="storage-settings";SelectStorage(root);return 0;}
            if(root==null && !localBundle)
                throw new IOException("未找到此 ArtArchive 档案库。请先登录 pCloud Drive，等待软件目录可用，再重新打开预览版。");
            string channel=localBundle ? Path.GetDirectoryName(Self) : Path.Combine(root,Software(root),Channel);
            if(!localBundle) {stage="confirm-publisher";Trust(channel,quiet);}
            stage="read-version";
            string pointer=Path.Combine(channel,Pointer);
            if(!File.Exists(pointer)) throw new IOException("pCloud 中还没有可用的预览版，请稍后再试。");
            string version=File.ReadAllText(pointer).Trim();
            if(!VersionName(version)) throw new InvalidDataException("版本号无效");
            stage="verify-signature";
            long size;
            string expected=VerifiedHash(Path.Combine(channel,version),version,out size);
            stage="choose-disk";
            string runtimeRoot=PreviewRuntime(root,version,expected,size);
            stage="verify-cache";
            string app=Cache(channel,version,runtimeRoot);
            stage="prepare-runtime";
            SweepRuntime(runtimeRoot);
            var start=PrepareStart(app,null,version,LocalDirectory(Path.Combine(runtimeRoot,"runtime")));
            foreach(var name in new[]{"ARTARCHIVE_PORTABLE_VERSION","ARTARCHIVE_PREVIEW_ROOT"}) start.EnvironmentVariables.Remove(name);
            start.EnvironmentVariables["ARTARCHIVE_PROFILE"]="preview";
            // The style library may read the owner's archive; the program never writes there in preview mode.
            if(root==null) start.EnvironmentVariables.Remove("ARTARCHIVE_PREVIEW_SOURCE");
            else start.EnvironmentVariables["ARTARCHIVE_PREVIEW_SOURCE"]=root;
            start.EnvironmentVariables["ARTARCHIVE_PREVIEW_BUILD"]=version;
            start.EnvironmentVariables["ARTARCHIVE_RUNTIME_ROOT"]=runtimeRoot;
            start.EnvironmentVariables["ARTARCHIVE_PREVIEW_LAUNCHER"]=Self;
            stage="start-client";
            if(args.Length==2 && args[0]=="--preview-check") {
                var report=Path.GetFullPath(args[1]);
                if(report.Contains("\"")) throw new InvalidDataException("无效测试路径");
                start.Arguments=args[0]+" \""+report+"\"";
                using(var p=Process.Start(start)){p.WaitForExit();return p.ExitCode;}
            }
            using(var p=Process.Start(start)){Log("started preview "+version+" runtime "+Path.GetPathRoot(runtimeRoot));}
            TrimComponents(runtimeRoot,version,1);
            return 0;
        } catch(Exception ex) {
            var native=ex as Win32Exception;
            Log("failure "+stage+" "+ex.GetType().Name
                +(native!=null ? " Win32="+native.NativeErrorCode : " HRESULT=0x"+ex.HResult.ToString("X8")));
            if(!quiet) MessageBox.Show(ex.Message+"\n\n启动步骤："+stage,Product,MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return 1;
        }
    }
#else
    [STAThread] static int Main(string[] args) {
        bool quiet=args.Contains("--quiet");
        if(quiet) args=args.Where(value=>value!="--quiet").ToArray();
        string stage="locate-drive";
        try {
            string name=Path.GetFileNameWithoutExtension(Self);
            bool localBundle=name=="ArtArchive Local";
            string root=FindRoot();
            if(args.SequenceEqual(new[]{"--storage"})) {
                stage="storage-settings";SelectStorage(root);return 0;
            }
            if(root==null && !localBundle)
                throw new IOException("未找到此 ArtArchive 档案库。请先登录 pCloud Drive，等待软件目录可用，再重新打开。");
            string software=localBundle ? Path.GetDirectoryName(Self) : Path.Combine(root,Software(root));
            stage="choose-disk";
            string runtimeRoot=RuntimeRoot(root,quiet);
            if(name=="创建桌面快捷方式") {
                stage="create-shortcut";
                Shortcut(software);Log("shortcut ready");
                if(!quiet) MessageBox.Show("已在当前 Windows 用户的桌面创建 ArtArchive 快捷方式。","ArtArchive");
                return 0;
            }
            if(name=="切换软件版本") {stage="switch-version";Switch(software,runtimeRoot);return 0;}
            stage="read-version";
            string version=File.ReadAllText(Path.Combine(software,Components,"current.txt")).Trim();
            stage="verify-cache";
            string app=Cache(software,version,runtimeRoot);
            stage="prepare-runtime";
            var start=PrepareStart(app,root,version,LocalDirectory(Path.Combine(runtimeRoot,"runtime")));
            if(runtimeRoot==Local) start.EnvironmentVariables.Remove("ARTARCHIVE_RUNTIME_ROOT");
            else start.EnvironmentVariables["ARTARCHIVE_RUNTIME_ROOT"]=runtimeRoot;
            // On the system disk the client starts in lightweight mode unless the owner chose otherwise there.
            if(OnSystemDisk(runtimeRoot)) start.EnvironmentVariables["ARTARCHIVE_SYSTEM_DISK"]="1";
            else start.EnvironmentVariables.Remove("ARTARCHIVE_SYSTEM_DISK");
            stage="start-client";
            if(args.Length==2 && (args[0]=="--drive-check" || (localBundle && args[0]=="--smoke-test"))) {
                var report=Path.GetFullPath(args[1]);
                if(report.Contains("\"")) throw new InvalidDataException("无效测试路径");
                start.Arguments=args[0]+" \""+report+"\"";
                using(var p=Process.Start(start)){p.WaitForExit();return p.ExitCode;}
            }
            using(var p=Process.Start(start)){Log("started "+version+" from "+(localBundle ? "local bundle" : Path.GetPathRoot(root)));}
            if(!localBundle) {
                TrimComponents(runtimeRoot,version,OnSystemDisk(runtimeRoot) ? 1 : 3);
                if(runtimeRoot!=Local) TrimComponents(Local,version,0);
            }
            return 0;
        } catch(Exception ex) {
            var native=ex as Win32Exception;
            Log("failure "+stage+" "+ex.GetType().Name
                +(native!=null ? " Win32="+native.NativeErrorCode : " HRESULT=0x"+ex.HResult.ToString("X8")));
            if(!quiet) MessageBox.Show(ex.Message+"\n\n启动步骤："+stage,"ArtArchive",MessageBoxButtons.OK,MessageBoxIcon.Warning);
            return 1;
        }
    }
#endif
}
