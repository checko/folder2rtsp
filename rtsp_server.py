
import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstRtspServer', '1.0')
from gi.repository import Gst, GstRtspServer, GLib
import os

class MyFactory(GstRtspServer.RTSPMediaFactory):
    def __init__(self, video_files):
        GstRtspServer.RTSPMediaFactory.__init__(self)
        self.video_files = video_files
        self.video_index = 0
        self.pipeline = None
        self.filesrc = None

    def do_create_element(self, url):
        pipeline_str = self.get_pipeline_string()
        self.pipeline = Gst.parse_launch(pipeline_str)
        self.filesrc = self.pipeline.get_by_name("my_filesrc")
        self.pipeline.get_bus().add_signal_watch()
        self.pipeline.get_bus().connect("message::eos", self.on_eos)
        return self.pipeline

    def get_pipeline_string(self):
        video_path = self.video_files[self.video_index]
        return f'( filesrc name=my_filesrc location="{video_path}" ! decodebin ! x264enc tune=zerolatency ! rtph264pay name=pay0 pt=96 )'

    def on_eos(self, bus, msg):
        print("End of stream, switching to next video")
        self.video_index = (self.video_index + 1) % len(self.video_files)
        video_path = self.video_files[self.video_index]
        self.pipeline.set_state(Gst.State.NULL)
        self.filesrc.set_property("location", video_path)
        self.pipeline.set_state(Gst.State.PLAYING)

class RTSPServer:
    def __init__(self, video_files):
        self.loop = GLib.MainLoop()
        self.server = GstRtspServer.RTSPServer()
        self.server.set_address("192.168.145.67")
        self.mounts = self.server.get_mount_points()
        self.factory = MyFactory(video_files)
        self.factory.set_shared(True)
        self.mounts.add_factory("/test", self.factory)
        self.server.attach(None)

    def run(self):
        self.loop.run()

if __name__ == '__main__':
    video_files = [os.path.abspath(f) for f in [
        './080229AA.MP4',
        './082751AA.MP4',
        './晚上下雨/173801AA.MP4',
        './晚上下雨/174910AA.MP4',
        './晚上下雨/174810AA.MP4',
        './Amba_stream1_20251012234922_3.mp4',
        './185635AA.MP4',
        './白天下雨/081954AA.MP4',
        './白天下雨/081853AA.MP4',
        './080255AA.MP4'
    ]]
    
    for video_file in video_files:
        if not os.path.exists(video_file):
            print(f"Error: Video file not found: {video_file}")
            exit(1)

    Gst.init(None)
    server = RTSPServer(video_files)
    print("RTSP server is running on rtsp://192.168.145.67:8554/test")
    server.run()
