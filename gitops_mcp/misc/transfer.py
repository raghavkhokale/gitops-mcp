""" Transfer a file into management ec2 instance. """
from time import sleep
from pathlib import Path
from base64 import b64encode
from zipfile import ZipFile, ZIP_DEFLATED
from requests import get, post
from click import secho
from gitops_mcp.utils.common import run_cmd, NON_INTERACTIVE_CMD, PORT_FWD_CMD, get_template
from gitops_mcp.utils.aws_session import AwsSession

class FileTransfer:
    """ FileTransfer class """
    def __init__(self, profile_name: str=None, debug=False)-> None:
        self.debug = debug
        self.session = AwsSession(profile_name=profile_name)
        self.profile_name = self.session.profile.profile_name
        self.instance_id = self.session.get_instance_id()
        self.local_port = 8158
        self.remote_port = 8158
        self.work_dir = "/tmp"

    def _get_encoded_server(self)-> str:
        template = get_template(template='server.j2', work_dir=self.work_dir, port=self.remote_port)
        return b64encode(template.encode()).decode()

    def _start_port_forwarding(self)-> None:
        cmd = PORT_FWD_CMD.format(profile_name=self.profile_name, instance_id=self.instance_id, local_port=self.local_port, remote_port=self.remote_port)
        run_cmd(command=f"{cmd} &", shell=True, debug=self.debug)

    def _get_cmd(self, command: str)-> str:
        return NON_INTERACTIVE_CMD.format(profile_name=self.profile_name, instance_id=self.instance_id, command=command)

    def _test_liveness(self)-> None:
        timesleep = 10
        count = 0
        while True:
            sleep(timesleep)
            response = get(f'http://localhost:{self.local_port}/liveness', timeout=timesleep)
            if response.status_code == 200:
                break

            if count < 1:
                self._start_port_forwarding()
                count += 1

    def _start_service(self)-> None:
        secho('\nSetup the file upload server...')
        run_cmd(command=self._get_cmd(f'bash -c \\"echo {self._get_encoded_server()} > {self.work_dir}/base64_encoded.py \\"'), debug=self.debug, abort_on_error=False)
        run_cmd(command=self._get_cmd(f'bash -c \\"base64 -d {self.work_dir}/base64_encoded.py > {self.work_dir}/server.py \\"'), debug=self.debug, abort_on_error=False)
        run_cmd(command=self._get_cmd(f'bash -c \\"nohup python3 {self.work_dir}/server.py > /dev/null 2>&1 &\\"'), debug=self.debug, abort_on_error=False)

        self._start_port_forwarding()
        self._test_liveness()

    def _is_compressed(self, filepath: Path)-> bool:
        """ Check if file is compressed """
        return filepath.suffix in ['.zip', '.tar', '.gz']

    def _zip_local_file(self, filepath: Path)-> Path:
        """ Zip local file """

        secho(f'Zip the local file {filepath}...')
        zip_filepath = filepath.with_suffix('.zip')
        ZipFile(file=zip_filepath, mode='w', compression=ZIP_DEFLATED).write(filename=filepath, arcname=filepath.name)
        return zip_filepath

    def _unzip_remote_file(self, zip_filepath: Path)-> None:
        """ Unzip remote file """

        secho(f'Unzip the remote file {self.session.profile.profile_name}:{zip_filepath}...')
        run_cmd(command=self._get_cmd(f'bash -c \\"unzip -d {self.work_dir} {zip_filepath}\\"'), debug=self.debug)

    def upload(self, filepath: Path, pod: str=None, timeout: int=30):
        """ Upload file onto management server """

        try:
            # Start the service
            self._start_service()

            # Compress the file
            zip_filepath = filepath if self._is_compressed(filepath) else self._zip_local_file(filepath)

            secho(f'\nUpload the file {zip_filepath}...')
            response = post(url=f'http://localhost:{self.local_port}/upload', files={"file": (zip_filepath.name, zip_filepath.read_bytes())}, timeout=timeout)

            if response.status_code == 200 and response.text == 'success':

                remote_zip_filepath = f'{self.work_dir}/{zip_filepath.name}'
                if pod:
                    run_cmd(command=self._get_cmd(f'kubectl cp {remote_zip_filepath} ping-cloud/{pod}-0:{remote_zip_filepath} -c {pod}'), debug=self.debug)
                    secho(f"\nThe file successfully uploaded in the pod at: {pod}-0:{remote_zip_filepath}\n", fg='green')
                else:
                    secho(f"\nThe file successfully uploaded in the management server at: {remote_zip_filepath}\n", fg='green')
                    # Unzip the remote file, if give file was uncompressed
                    if not self._is_compressed(filepath):
                        self._unzip_remote_file(zip_filepath=f'{self.work_dir}/{zip_filepath.name}')

        except Exception as err:
            secho(f'Error: {err}\n', fg='red')
        finally:
            self._cleanup()

    def _cleanup(self)-> None:
        run_cmd(command=self._get_cmd(f'bash -c \\"rm {self.work_dir}/base64_encoded.py {self.work_dir}/server.py\\"'), debug=self.debug)
        run_cmd(command=self._get_cmd(f'bash -c \\"pkill -f {self.work_dir}/server.py\\"'), debug=self.debug)
        run_cmd(command="ps aux | grep AWS-StartPortForwardingSession | grep -v grep | awk '{print $2}' | xargs kill -9", shell=True, debug=self.debug)
        secho('The cleanup completed.')
