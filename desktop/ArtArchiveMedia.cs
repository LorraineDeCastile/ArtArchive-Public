using System;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

internal static class ArtArchiveMedia {
    [STAThread]
    private static int Main(string[] args) {
        try {
            if (args.Length < 2 || !File.Exists(args[1])) return 2;
            Uri uri = new Uri(Path.GetFullPath(args[1]));
            if (args[0] == "frame" && args.Length == 3) return Frame(uri,args[2]);
            if (args[0] != "play") return 2;
            var window = new Window { Title=Path.GetFileName(args[1]), Width=850, Height=560, Background=Brushes.Black };
            var player = new MediaElement { Source=uri, LoadedBehavior=MediaState.Manual, UnloadedBehavior=MediaState.Close,
                                            Stretch=Stretch.Uniform };
            var body = new DockPanel();
            var toolbar = new StackPanel {Orientation=Orientation.Horizontal};
            var play=new Button {Content=" 播放 "};
            var pause=new Button {Content=" 暂停 "};
            play.Click+=(s,e)=>player.Play(); pause.Click+=(s,e)=>player.Pause();
            toolbar.Children.Add(play);toolbar.Children.Add(pause);
            DockPanel.SetDock(toolbar,Dock.Bottom);body.Children.Add(toolbar);body.Children.Add(player);window.Content=body;
            player.MediaFailed+=(s,e)=>{MessageBox.Show(window,"Windows 无法解码此视频。请使用已安装的播放器打开。","视频预览");window.Close();};
            window.Loaded+=(s,e)=>player.Play();
            window.Closed+=(s,e)=>player.Close();
            return new Application().Run(window);
        } catch {return 1;}
    }

    private static int Frame(Uri uri,string output) {
        var player=new MediaPlayer { IsMuted=true,ScrubbingEnabled=true };
        var loop=new DispatcherFrame();
        var timer=new DispatcherTimer { Interval=TimeSpan.FromMilliseconds(150) };
        var limit=DateTime.UtcNow.AddSeconds(9);
        bool ready=false; int ticks=0; int result=1;
        player.MediaOpened+=(s,e)=>{
            if (player.NaturalDuration.HasTimeSpan)
                player.Position=TimeSpan.FromSeconds(Math.Min(1,player.NaturalDuration.TimeSpan.TotalSeconds/4));
            ready=true;
        };
        player.MediaFailed+=(s,e)=>loop.Continue=false;
        timer.Tick+=(s,e)=>{
            if (DateTime.UtcNow>=limit) {loop.Continue=false;return;}
            if (!ready || ++ticks<4 || player.NaturalVideoWidth==0 || player.NaturalVideoHeight==0) return;
            try {
                double scale=Math.Min(1,240.0/Math.Max(player.NaturalVideoWidth,player.NaturalVideoHeight));
                int w=Math.Max(1,(int)(player.NaturalVideoWidth*scale)), h=Math.Max(1,(int)(player.NaturalVideoHeight*scale));
                var drawing=new DrawingVisual();
                using(var ctx=drawing.RenderOpen())ctx.DrawVideo(player,new Rect(0,0,w,h));
                var img=new RenderTargetBitmap(w,h,96,96,PixelFormats.Pbgra32);img.Render(drawing);
                var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(img));
                using(var dest=File.Open(output,FileMode.CreateNew))png.Save(dest);
                result=0;
            } finally {loop.Continue=false;}
        };
        try {player.Open(uri);player.Play();timer.Start();Dispatcher.PushFrame(loop);}
        finally {timer.Stop();player.Close();}
        return result;
    }
}
