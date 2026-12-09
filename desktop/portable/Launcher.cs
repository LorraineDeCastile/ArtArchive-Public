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

class Portable {
    const string Relative = @"ArtArchiveData\ArtArchive";
    const string Software = "08_软件程序", Components = "程序运行组件", Versions = "历史软件版本";
    const string Library = "2e3bf3b1-1d74-476c-9e26-3f2552f325b1";
    static readonly string Self = Assembly.GetExecutingAssembly().Location;
    static readonly string Local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ArtArchive-Public","Launcher");

    static bool Matches(string root) {
        try {
            var marker=Path.Combine(root,Software,Components,"library.id");
            return Directory.Exists(Path.Combine(root,"04_角色创作档案"))
                && File.Exists(marker) && File.ReadAllText(marker).Trim()==Library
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

    static bool VersionName(string v) {return Regex.IsMatch(v,@"\A[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}\z");}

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

    static long FreeBytes(DriveInfo drive,string archive) {
        try {
            if(archive!=null && string.Equals(Path.GetPathRoot(archive),drive.Name,StringComparison.OrdinalIgnoreCase))
                return 0;
            if(!drive.IsReady || drive.DriveType!=DriveType.Fixed ||
               !string.Equals(drive.DriveFormat,"NTFS",StringComparison.OrdinalIgnoreCase) ||
               string.Equals(drive.VolumeLabel,"pCloud Drive",StringComparison.OrdinalIgnoreCase))
                return 0;
            return drive.AvailableFreeSpace;
        } catch(IOException) {return 0;}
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
            string path=Path.Combine(drive,"ArtArchive-Public-Runtime",user.Value);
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

    static string RuntimeRoot(string archive) {
        var drives=EligibleDrives(archive);
        string preferred=ReadDrive(PreferredDrive), previous=ReadDrive(AutoDrive);
        if(string.Equals(previous,Path.GetPathRoot(Local),StringComparison.OrdinalIgnoreCase)) previous="";
        foreach(var drive in new[]{preferred,previous}.Concat(drives).Distinct().Where(drives.Contains)) {
            string path;
            try { path=PrivateRuntime(drive); }
            catch(IOException) {continue;}
            catch(UnauthorizedAccessException) {continue;}
            try { if(drive!=preferred) SaveDrive(AutoDrive,drive); }
            catch(IOException) {} catch(UnauthorizedAccessException) {}
            return path;
        }
        throw new IOException("未找到可用且至少有 1 GiB 空间的本机 NTFS 磁盘");
    }

    static void SelectStorage(string archive) {
        const string automatic="自动选择本机磁盘";
        using(var form=new Form()) {
            form.Text="ArtArchive · 本机运行和缓存位置";form.Width=440;form.Height=160;
            var box=new ComboBox {Dock=DockStyle.Top,DropDownStyle=ComboBoxStyle.DropDownList};
            box.Items.Add(automatic);
            box.Items.AddRange(EligibleDrives(archive));
            box.SelectedItem=ReadDrive(PreferredDrive);
            if(box.SelectedIndex<0) box.SelectedIndex=0;
            var ok=new Button {Text="保存，下次启动时生效",Dock=DockStyle.Bottom,DialogResult=DialogResult.OK};
            form.Controls.Add(box);form.Controls.Add(ok);form.AcceptButton=ok;
            if(form.ShowDialog()!=DialogResult.OK) return;
            if(box.SelectedIndex==0) SaveDrive(PreferredDrive,"");
            else {
                string drive=(string)box.SelectedItem;
                PrivateRuntime(drive);
                SaveDrive(PreferredDrive,drive);
            }
        }
    }

    static string VerifiedHash(string dir,string version,out long size) {
        if(!VersionName(version)) throw new InvalidDataException("版本号无效");
        var lines=File.ReadAllLines(Path.Combine(dir,"release.info"));
        if(lines.Length!=4 || lines[0]!=version || !long.TryParse(lines[1],out size) || size<1 || size>160*1024*1024
            || !Regex.IsMatch(lines[2],@"\A[a-f0-9]{64}\z")) throw new InvalidDataException("发布清单无效");
        using(var key=new RSACryptoServiceProvider()) using(var reader=new StreamReader(
            Assembly.GetExecutingAssembly().GetManifestResourceStream("PortablePublicKey"))) {
            key.PersistKeyInCsp=false;
            key.FromXmlString(reader.ReadToEnd());
            if(!key.VerifyData(Encoding.ASCII.GetBytes(string.Join("\n",lines.Take(3))+"\n"),"SHA256",Convert.FromBase64String(lines[3])))
                throw new InvalidDataException("版本签名无效，请等待云盘同步完成后重试");
        }
        return lines[2];
    }

    static string Cache(string software,string version,string runtimeRoot) {
        if(!VersionName(version)) throw new InvalidDataException("版本号无效");
        string folder=Path.Combine(software,Versions,version);
        long size;
        string expected=VerifiedHash(folder,version,out size);
        string components=LocalDirectory(Path.Combine(LocalDirectory(runtimeRoot),"components"));
        string cache=LocalDirectory(Path.Combine(LocalDirectory(Path.Combine(components,version)),expected));
        string app=Path.Combine(cache,"ArtArchive.exe");
        if(File.Exists(app) && (File.GetAttributes(app)&FileAttributes.ReparsePoint)!=0)
            throw new IOException("缓存程序不可为链接");
        if(File.Exists(app) && new FileInfo(app).Length==size && Hash(app)==expected) return app;
        string temp=Path.Combine(cache,Guid.NewGuid().ToString("N")+".tmp");
        try {
            File.Copy(Path.Combine(folder,"ArtArchive.exe"),temp,false);
            if(new FileInfo(temp).Length!=size || Hash(temp)!=expected) throw new InvalidDataException("程序组件校验不符，请等待云盘同步完成");
            if(File.Exists(app)) File.Replace(temp,app,null);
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
            foreach(var folder in folders.Skip(retain)) {
                foreach(var cache in Directory.GetDirectories(folder)) {
                    string digest=Path.GetFileName(cache), app=Path.Combine(cache,"ArtArchive.exe");
                    if(!Regex.IsMatch(digest,@"\A[a-f0-9]{64}\z") ||
                       (File.GetAttributes(cache)&FileAttributes.ReparsePoint)!=0) continue;
                    if(Directory.GetFileSystemEntries(cache).Length!=1 || !File.Exists(app) ||
                       (File.GetAttributes(app)&FileAttributes.ReparsePoint)!=0 || Hash(app)!=digest) continue;
                    try {File.Delete(app);Directory.Delete(cache);} catch(IOException) {} catch(UnauthorizedAccessException) {}
                }
                if(Directory.GetFileSystemEntries(folder).Length==0) Directory.Delete(folder);
            }
        } catch(IOException) {} catch(UnauthorizedAccessException) {}
    }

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
            string software=localBundle ? Path.GetDirectoryName(Self) : Path.Combine(root,Software);
            string runtimeRoot=RuntimeRoot(root);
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
            stage="start-client";
            if(args.Length==2 && (args[0]=="--drive-check" || (localBundle && args[0]=="--smoke-test"))) {
                var report=Path.GetFullPath(args[1]);
                if(report.Contains("\"")) throw new InvalidDataException("无效测试路径");
                start.Arguments=args[0]+" \""+report+"\"";
                using(var p=Process.Start(start)){p.WaitForExit();return p.ExitCode;}
            }
            using(var p=Process.Start(start)){Log("started "+version+" from "+(localBundle ? "local bundle" : Path.GetPathRoot(root)));}
            if(!localBundle) {
                TrimComponents(runtimeRoot,version,3);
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
}
